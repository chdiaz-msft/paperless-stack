import hashlib
import io
import json
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.db.models import Prefetch, Q
from django.http import FileResponse, HttpResponse, HttpResponseBase, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import extraction, regions, stickers
from .access import editable, restricted_sources, sources, visible
from .models import Batch, Document, Event, Projection, Source, Upload
from .processing import (
    NUMERIC,
    ROW_FIELDS,
    ROW_TYPES,
    StaleProposalError,
    apply_values,
    checked_proposal,
    eligibility,
    group,
    match_rows,
    row_changes,
    run,
    snapshot,
)
from .search import related
from .sync import _derived
from .types import AnyUser, AuthenticatedHttpRequest, JSONObject

MAX_UPLOADS = 25
MAX_DOCUMENTS = 100_000


def _upload_error(count: int, expected: str) -> str | None:
    if not 1 <= count <= MAX_UPLOADS:
        return "Choose 1 to 25 PDFs."
    if expected:
        if (
            not expected.isdecimal()
            or len(expected) > len(str(MAX_DOCUMENTS))
            or not 1 <= int(expected) <= MAX_DOCUMENTS
        ):
            return "Expected documents must be a whole number from 1 to 100000."
        if count != 1:
            return "Expected documents applies to one stack PDF at a time."
    return None


@login_required
@permission_required("documents.view_document", raise_exception=True)
@require_http_methods(["GET", "POST"])
@never_cache
def intake(request: AuthenticatedHttpRequest) -> HttpResponseBase:
    if request.method == "POST":
        if not request.user.has_perm("documents.change_document"):
            raise PermissionDenied
        files = request.FILES.getlist("pdf")
        expected = request.POST.get("expected_documents", "").strip()
        if error := _upload_error(len(files), expected):
            return HttpResponse(error, status=400)
        limit = settings.LAB_MAX_UPLOAD_MIB
        with transaction.atomic():
            batch = Batch.objects.create(owner=request.user)
            for file in files:
                upload = Upload(batch=batch, filename=file.name or "")
                if not file.size or file.size > limit * 1024 * 1024:
                    upload.outcome = f"Rejected: empty file or over {limit} MiB"
                else:
                    try:
                        data = file.read()
                        if len(data) != file.size:
                            raise OSError("Incomplete upload")
                        with transaction.atomic():
                            upload.source, created = Source.objects.get_or_create(
                                owner=request.user,
                                sha256=hashlib.sha256(data).hexdigest(),
                                defaults={
                                    "filename": file.name,
                                    "data": data,
                                    "expected_documents": int(expected) if expected else None,
                                },
                            )
                        upload.outcome = "Received" if created else "Exact duplicate"
                    except (DatabaseError, OSError):
                        upload.source = None
                        upload.outcome = "Failed: original not preserved. Upload again."
                upload.save()
        return redirect("intake")
    uploads = (
        Upload.objects.select_related("source")
        .defer("source__data", "source__analysis")
        .exclude(source_id__in=restricted_sources(request.user))
        .prefetch_related(
            Prefetch(
                "source__documents",
                queryset=Document.objects.filter(active=True).order_by("group_position"),
                to_attr="current",
            )
        )
    )
    batches = (
        Batch.objects.filter(owner=request.user)
        .order_by("-created_at")
        .prefetch_related(Prefetch("uploads", queryset=uploads))
    )
    # source_count/document_count are display-only attributes for intake.html;
    # `current` is the Prefetch(to_attr=...) list above.
    for batch in batches:
        unique = {item.source_id: item.source for item in batch.uploads.all() if item.source is not None}
        counts = [len(source.current) for source in unique.values()]  # type: ignore[attr-defined]  # Prefetch to_attr
        batch.source_count = len(unique)  # type: ignore[attr-defined]  # template-only attribute
        batch.document_count = sum(counts)  # type: ignore[attr-defined]  # template-only attribute
    return render(
        request,
        "intake.html",
        {"batches": batches, "max_upload_mib": settings.LAB_MAX_UPLOAD_MIB, "sticker_sheet": stickers.PER_SHEET},
    )


@login_required
@permission_required("documents.view_document", raise_exception=True)
@require_GET
def sticker_sheet(request: AuthenticatedHttpRequest) -> HttpResponseBase:
    """Printable numbered QR stickers for the first page of each document in a stack."""
    try:
        start = int(request.GET.get("start", 1))
        count = int(request.GET.get("count", stickers.PER_SHEET))
    except ValueError:
        return HttpResponse("start and count must be whole numbers.", status=400)
    if not (start >= 1 and 1 <= count <= stickers.MAX_STICKERS and start + count <= MAX_DOCUMENTS):
        return HttpResponse(f"Choose 1 to {stickers.MAX_STICKERS} stickers numbered below 100000.", status=400)
    return FileResponse(
        io.BytesIO(stickers.sheet(start, count)),
        content_type="application/pdf",
        filename=f"qr-stickers-{start:04d}-{start + count - 1:04d}.pdf",
    )


@login_required
@permission_required("documents.view_document", raise_exception=True)
@require_GET
@never_cache
def intake_status(request: AuthenticatedHttpRequest) -> JsonResponse:
    """Live progress for the intake page; same visibility as intake()."""
    ids: list[UUID] = []
    for value in request.GET.getlist("id")[:100]:
        try:
            ids.append(UUID(value))
        except ValueError:
            return JsonResponse({"error": "Invalid source ID."}, status=400)
    rows = (
        Source.objects.filter(pk__in=ids, upload__batch__owner=request.user)
        .exclude(pk__in=restricted_sources(request.user))
        .distinct()
        .values_list("id", "state", "progress", "error")
    )
    return JsonResponse(
        {
            "sources": {
                str(pk): {"state": state, "progress": progress, "error": error} for pk, state, progress, error in rows
            }
        }
    )


@login_required
@permission_required(("documents.view_document", "documents.change_document"), raise_exception=True)
@require_POST
@transaction.atomic
def retry(request: AuthenticatedHttpRequest, pk: UUID) -> HttpResponseBase:
    allowed = Source.objects.exclude(pk__in=restricted_sources(request.user))
    source = get_object_or_404(allowed.select_for_update(), pk=pk, owner=request.user, state="Failed")
    Event.objects.create(
        source=source,
        actor=request.user.username,
        action="Retry",
        before={"error": source.error, "attempts": source.attempts},
    )
    source.state, source.error, source.attempts, source.lease = "Received", "", 0, None
    source.save(update_fields=["state", "error", "attempts", "lease"])
    return redirect("intake")


@login_required
@require_GET
@never_cache
def original(request: AuthenticatedHttpRequest, pk: UUID) -> HttpResponseBase:
    allowed = sources(request.user).exclude(pk__in=restricted_sources(request.user))
    source = get_object_or_404(allowed, pk=pk)
    return FileResponse(io.BytesIO(bytes(source.data)), filename=source.filename, content_type="application/pdf")


def retryable(doc: Document, job: Projection | None) -> bool:
    if (
        not job
        or job.state != "Failed"
        or doc.sync_state != "Failed"
        or doc.state != "Indexed"
        or doc.candidate
        or doc.issues
    ):
        return False
    # Never repeat a possibly accepted upload. Poll an existing task, patch a
    # known document, or retry a failure known to precede submission.
    return job.error not in {
        "duplicate",
        "trash",
        "upload_uncertain",
        "reconcile_prior_upload",
        "original_mismatch",
        "task_failed",
    } and bool(
        job.task_id
        or doc.paperless_id
        or job.error in {"unmapped_identity", "unmapped_operator", "owner_access_denied"}
    )


def payload(doc: Document, user: AnyUser) -> JSONObject:
    history = doc.source.events.filter(Q(document=doc) | Q(document=None)).order_by("-created_at")
    current = snapshot(doc)
    job = Projection.objects.filter(document=doc, revision=doc.revision).first()
    retired = doc.source.documents.filter(active=False).order_by("-grouping_revision").prefetch_related("lines")
    return {
        **current,
        "id": str(doc.pk),
        "filename": doc.source.filename,
        "url": reverse("review", args=[doc.pk]),
        "grouping_revision": doc.grouping_revision,
        "retired": [
            {
                "id": str(d.pk),
                "revision": d.grouping_revision,
                "pages": d.pages,
                "doc_type": d.doc_type,
                "headers": d.headers,
                "rows": [line.cells for line in d.lines.all()],
            }
            for d in retired
        ],
        "page_issues": {str(n): page.get("issues", []) for n, page in enumerate(doc.source.analysis, 1)},
        "regions_url": reverse("regions", args=[doc.pk]),
        "orientation": {
            str(n): page["orientation"]["angle"]
            for n, page in enumerate(doc.source.analysis, 1)
            if (page.get("orientation") or {}).get("angle")
        },
        "ocr": {
            str(n): page["text"] for n, page in enumerate(doc.source.analysis, 1) if page.get("method") == "offline_ocr"
        },
        "numeric": sorted(NUMERIC),
        "eligibility": eligibility(doc, current["rows"]),
        "table": extraction.table_context(doc.source.analysis, doc.pages) if doc.doc_type in ROW_TYPES else None,
        "revision": doc.revision,
        "source_revision": doc.source.revision,
        "pdf_url": reverse("original", args=[doc.source_id]),
        "page_count": len(doc.source.analysis),
        "sync_state": job.state if job else doc.sync_state,
        "sync_error": job.error if job else "",
        "can_retry": retryable(doc, job),
        "groups": list(
            doc.source.documents.filter(active=True).order_by("group_position").values_list("pages", flat=True)
        ),
        "types": list(extraction.REQUIRED),
        "required": extraction.REQUIRED,
        "row_fields": ROW_FIELDS,
        "candidate": doc.candidate,
        "can_edit": editable(doc, user),
        "related": related(doc, user),
        "history": [
            {
                "actor": e.actor,
                "time": e.created_at.isoformat(),
                "action": e.action,
                "note": e.after.get("note", "") if isinstance(e.after, dict) else "",
                "before": e.before,
                "after": e.after,
            }
            for e in history
        ],
    }


@transaction.atomic
def edit(  # noqa: C901, PLR0912, PLR0915 -- pre-existing; see GUARDRAILS_TODO.md
    doc: Document, user: User, form: QueryDict
) -> Document:
    action = form.get("action")
    note = (form.get("note") or "").strip()
    selected = form.get("doc_type", "")
    kind = extraction.canonical_type(selected)
    if selected and not kind:
        raise ValueError("Select one of the six supported types.")
    before = snapshot(doc)
    if action == "retry_sync":
        job = Projection.objects.select_for_update().filter(document=doc, revision=doc.revision).first()
        if job is None or not retryable(doc, job) or not eligibility(doc, before["rows"])["eligible"]:
            raise ValueError("This sync cannot be retried. Check the current revision and reconcile the repository.")
        Event.objects.create(
            source=doc.source,
            document=doc,
            actor=user.username,
            action=action,
            before={"state": job.state, "error": job.error, "attempts": job.attempts},
            after={"state": "Pending", "revision": doc.revision, "note": note},
        )
        job.state, job.error = "Pending", ""
        job.save(update_fields=["state", "error"])
        doc.sync_state = "Pending"
        doc.save(update_fields=["sync_state"])
        doc.source.revision += 1
        doc.source.save(update_fields=["revision"])
        return doc
    if action == "regroup":
        if not note:
            raise ValueError("Explain the page changes.")
        docs = group(doc.source, json.loads(form.get("groups", "")), user.username, note)
        return next(item for item in docs if doc.pages[0] in item.pages)
    proposal = checked_proposal(doc) if action == "accept" and doc.candidate else None
    doc.revision += 1
    if action == "rerun" and not doc.candidate:
        if doc.sync_state in ("Pending", "Running"):
            raise ValueError("Finish publishing the current revision before rerunning extraction.")
        doc.candidate = run(doc, kind or None)
    elif action in ("accept", "discard") and doc.candidate:
        if action == "accept" and proposal is not None:
            matches = json.loads(form.get("correspondence", "[]"))
            match_rows(proposal, matches, json.loads(form.get("deleted", "[]")), before["row_details"])
            apply_values(doc, proposal)
        before["proposal_run"] = doc.candidate.get("run_id")
        doc.candidate = None
    elif action in ("save", "approve"):
        if doc.candidate:
            raise ValueError("Accept or discard the pending proposal first.")
        if doc.doc_type != kind:
            raise ValueError("Rerun extraction after changing the document type.")
        result = {
            "headers": json.loads(form.get("headers", "")),
            "rows": json.loads(form.get("rows", "")),
            "doc_type": kind,
            "issues": doc.extraction_issues,
            "evidence": doc.evidence,
        }
        apply_values(doc, result, action == "approve", note)
    else:
        raise ValueError("Action unavailable for this revision.")
    doc.save()
    doc.source.revision += 1
    doc.source.save(update_fields=["revision"])
    after = {
        **snapshot(doc),
        "note": note,
        "proposal": doc.candidate,
        "revision": doc.revision,
        "sync_state": doc.sync_state,
    }
    if action in ("save", "approve"):
        after["submitted_headers"] = result["headers"]
    if action in ("save", "approve", "accept"):
        submitted = proposal if action == "accept" else result
        if submitted is not None:
            after["row_changes"] = row_changes(before["rows"], submitted["rows"], after["rows"])
    Event.objects.create(
        source=doc.source, document=doc, actor=user.username, action=action, before=before, after=after
    )
    return doc


@login_required
@require_GET
@never_cache
def review_regions(request: AuthenticatedHttpRequest, pk: UUID) -> JsonResponse:
    """Where reviewed values are printed. Separate from the page: scans need OCR on first view."""
    doc = get_object_or_404(visible(request.user).select_related("source"), pk=pk)
    return JsonResponse(regions.locate(bytes(doc.source.data), doc.source.analysis, snapshot(doc), doc.source.sha256))


@login_required
@require_http_methods(["GET", "POST"])
@never_cache
def review(  # noqa: C901, PLR0911, PLR0912 -- pre-existing; see GUARDRAILS_TODO.md
    request: AuthenticatedHttpRequest, pk: UUID
) -> HttpResponseBase:
    as_json = request.headers.get("Accept") == "application/json"
    if request.method == "GET":
        doc = get_object_or_404(visible(request.user).select_related("source").defer("source__data"), pk=pk)
        if request.GET.get("pdf") == "group":
            return FileResponse(io.BytesIO(_derived(doc)), filename=f"{doc.pk}.pdf", content_type="application/pdf")
        if as_json:
            return JsonResponse(payload(doc, request.user))
        return render(request, "review.html", {"payload": payload(doc, request.user)})
    doc = get_object_or_404(Document.objects.filter(source__in=sources(request.user)), pk=pk)
    try:
        with transaction.atomic():
            source = Source.objects.select_for_update().defer("data").get(pk=doc.source_id)
            doc = Document.objects.select_for_update().get(pk=pk)
            doc.source = source
            if not doc.active:
                target = source.documents.get(active=True, pages__contains=[doc.pages[0]])
                message = "Page grouping changed. Open the replacement document to compare your edits."
                if as_json:
                    return JsonResponse({"error": message, "url": reverse("review", args=[target.pk])}, status=409)
                return HttpResponse(message, status=409)
            if not editable(doc, request.user):
                raise PermissionDenied
            if str(doc.revision) != request.POST.get("revision") or str(source.revision) != request.POST.get(
                "source_revision"
            ):
                raise StaleProposalError(
                    f"Another edit was saved. Current revision: {doc.revision}; "
                    f"source revision: {source.revision}. Refresh before continuing."
                )
            target = edit(doc, request.user, request.POST)
    except StaleProposalError as error:
        if as_json:
            return JsonResponse({"error": str(error)}, status=409)
        return HttpResponse(str(error), status=409)
    except ValueError as error:
        if as_json:
            return JsonResponse({"error": str(error)}, status=400)
        messages.error(request, str(error))
        return redirect("review", pk=pk)
    if as_json:
        if request.headers.get("X-Review-Workspace") == "1":
            messages.success(request, "Review updated.")
            return JsonResponse({"url": reverse("review", args=[target.pk])})
        return JsonResponse(payload(target, request.user))
    messages.success(request, "Review updated.")
    return redirect("review", pk=target.pk)
