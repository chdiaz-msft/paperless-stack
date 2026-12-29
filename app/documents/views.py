import hashlib
import io
import json
from collections.abc import Sequence
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.files import File
from django.db import DatabaseError, transaction
from django.db.models import Prefetch, Q
from django.http import FileResponse, HttpResponse, HttpResponseBase, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import extraction, regions
from .access import editable, restricted_sources, sources, visible
from .llm import review_state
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
from .sample import packet
from .search import issue_label, related, visible_issues
from .spend import LimitReached, work_allowed
from .storage import MAX_FILE, ArchiveError, check_intake, receive, source_bytes
from .sync import _derived
from .types import AnyUser, AuthenticatedHttpRequest, JSONObject

MAX_UPLOADS = 25
MAX_ARCHIVE_UPLOADS = 5
MAX_UPLOAD_BYTES = MAX_FILE


def archive_batch(batch: Batch, files: Sequence["File[bytes]"]) -> HttpResponseBase:
    try:
        check_intake()
        if not work_allowed():
            raise LimitReached
    except (ArchiveError, DatabaseError, LimitReached):
        return HttpResponse("Intake unavailable. Keep your originals.", status=503)
    batch.save()
    for file in files:
        filename = file.name or "original.pdf"
        try:
            if not file.size or file.size > MAX_UPLOAD_BYTES:
                raise ArchiveError
            data = file.read()
            if len(data) != file.size:
                raise ArchiveError
            receive(batch, filename, data)
        except (OSError, DatabaseError, LimitReached):
            Upload.objects.create(
                batch=batch,
                filename=filename,
                outcome="No receipt confirmed. Keep the original and retry or contact the operator.",
            )
    return redirect("intake")


@login_required
@permission_required("documents.view_document", raise_exception=True)
@require_http_methods(["GET", "POST"])
@never_cache
def intake(request: AuthenticatedHttpRequest) -> HttpResponseBase:  # noqa: C901, PLR0912 -- demo intake paths
    demo: bool = getattr(settings, "LAB_DEMO", False)
    if request.method == "POST":
        if not request.user.has_perm("documents.change_document"):
            raise PermissionDenied
        batch = Batch(owner=request.user)
        sample = demo and request.POST.get("sample") == "1"
        files: Sequence[File[bytes]] = (
            list(packet(batch.pk.hex[:8].upper())) if sample else request.FILES.getlist("pdf")
        )
        limit = MAX_ARCHIVE_UPLOADS if settings.LAB_STANDALONE else MAX_UPLOADS
        if not 1 <= len(files) <= limit:
            return HttpResponse(f"Choose 1 to {limit} PDFs.", status=400)
        if settings.LAB_STANDALONE:
            return archive_batch(batch, files)
        allowed: dict[str, str] | None = None
        if demo and not sample:
            manifest = settings.BASE_DIR.parent / "phase1" / "fixtures" / "manifest.json"
            allowed = {
                item["sha256"]: item["path"]
                for item in json.loads(manifest.read_text())["sources"]
                if item["provenance"] == "synthetic"
            }
        with transaction.atomic():
            batch.save()
            for file in files:
                upload = Upload(batch=batch, filename="Unrecognized PDF" if allowed is not None else file.name or "")
                if not file.size or file.size > MAX_UPLOAD_BYTES:
                    upload.outcome = "Rejected: empty file or over 25 MiB"
                else:
                    try:
                        data = file.read()
                        if len(data) != file.size:
                            raise OSError("Incomplete upload")
                        digest = hashlib.sha256(data).hexdigest()
                        if allowed is not None and digest not in allowed:
                            upload.outcome = r"Rejected: choose a synthetic PDF from phase1\fixtures."
                            upload.save()
                            continue
                        upload.filename = allowed[digest] if allowed is not None else file.name or ""
                        with transaction.atomic():
                            upload.source, created = Source.objects.get_or_create(
                                owner=request.user,
                                sha256=digest,
                                defaults={"filename": upload.filename, "data": data},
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
        batch.po_keys = sorted(  # type: ignore[attr-defined]  # template-only attribute
            {
                key
                for source in unique.values()
                for doc in source.current  # type: ignore[attr-defined]  # Prefetch to_attr
                for key in doc.headers.get("PO_NUMBER", [])
            }
        )
        for upload in batch.uploads.all():
            if upload.source is None:
                continue
            for doc in upload.source.current:  # type: ignore[attr-defined]  # Prefetch to_attr
                if doc.issues:
                    doc.first_issue = issue_label(doc.issues[0])
    return render(request, "intake.html", {"batches": batches, "demo": demo})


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
    try:
        data = source_bytes(source)
    except ArchiveError:
        return HttpResponse("Verified original unavailable.", status=503)
    return FileResponse(io.BytesIO(data), filename=source.filename, content_type="application/pdf")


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
    table = extraction.table_context(doc.source.analysis, doc.pages) if doc.doc_type in ROW_TYPES else None
    currencies = {row["CURRENCY"] for row in current["rows"] if row.get("CURRENCY")}
    if table and len(currencies) == 1:
        table["currency"] = next(iter(currencies))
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
        "table": table,
        "currencies": extraction.CURRENCIES,
        "revision": doc.revision,
        "source_revision": doc.source.revision,
        "pdf_url": reverse("original", args=[doc.source_id]),
        "page_count": len(doc.source.analysis),
        "sync_state": job.state if job else doc.sync_state,
        "standalone": settings.LAB_STANDALONE,
        "model_state": review_state(doc),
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
        "display_issues": visible_issues(doc.issues),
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
        if settings.LAB_STANDALONE:
            raise ValueError("Repository publishing is disabled.")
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
    if action == "rerun" and settings.LAB_STANDALONE and review_state(doc) != "Manual":
        raise ValueError("Review the current extraction or retry the failed job.")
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
        if doc.doc_type != kind and not settings.LAB_STANDALONE:
            raise ValueError("Rerun extraction after changing the document type.")
        evidence = dict(doc.evidence)
        if doc.doc_type != kind:
            evidence.pop("DOC_TYPE", None)
        result = {
            "headers": json.loads(form.get("headers", "")),
            "rows": json.loads(form.get("rows", "")),
            "doc_type": kind,
            "issues": doc.extraction_issues,
            "evidence": evidence,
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
    try:
        data = source_bytes(doc.source)
    except ArchiveError:
        return JsonResponse({"error": "Verified original unavailable."}, status=503)
    return JsonResponse(regions.locate(data, doc.source.analysis, snapshot(doc), doc.source.sha256))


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
            try:
                data = _derived(doc)
            except ArchiveError:
                return HttpResponse("Verified original unavailable.", status=503)
            return FileResponse(io.BytesIO(data), filename=f"{doc.pk}.pdf", content_type="application/pdf")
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
