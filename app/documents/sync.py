"""Explicitly enabled lab projection. Never submit an uncertain upload twice."""

from urllib.parse import urlsplit
from uuid import UUID

import pymupdf as fitz
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import F, Q

from .models import Document, Event, Projection
from .paperless import Client, PaperlessError
from .repositories import lock_paperless_document
from .storage import source_bytes
from .types import JSONObject

MAX_ATTEMPTS = 60


class BlockedError(Exception):
    """A fixed, non-sensitive reason suitable for the projection record."""


def _configuration() -> tuple[Client, JSONObject]:
    url = settings.LAB_REPOSITORY_URL
    token = settings.LAB_REPOSITORY_TOKEN
    mapping = settings.LAB_MAPPING
    try:
        target = urlsplit(url)
        if (
            target.scheme not in ("http", "https")
            or not target.port
            or target.netloc not in (f"127.0.0.1:{target.port}", f"[::1]:{target.port}")
            or target.path not in ("", "/")
            or target.query
            or target.fragment
            or not isinstance(token, str)
            or not token.strip()
            or not isinstance(mapping, dict)
        ):
            raise ValueError
        for name in ("types", "vendors", "fields", "operators"):
            if name == "operators" and name not in mapping:
                continue
            table = mapping[name]
            if not isinstance(table, dict) or (not table and name != "fields"):
                raise ValueError
            for label, pk in table.items():
                if not isinstance(label, str) or not label.strip() or type(pk) is not int or pk < 1:
                    raise ValueError
        fields: dict[str, int] = mapping["fields"]
        if fields.keys() - {"DOC_DATE", "DOC_ID", "TOTAL_AMOUNT", "BOL_NUMBER", "SHIPMENT_NO"} or len(
            set(fields.values())
        ) != len(fields):
            raise ValueError
        return Client(url, token), mapping
    except (ValueError, TypeError, KeyError):
        raise ImproperlyConfigured("Invalid isolated lab URL, token or mapping") from None


def _derived(doc: Document) -> bytes:
    with fitz.open(stream=source_bytes(doc.source), filetype="pdf") as source, fitz.open() as pdf:
        if not isinstance(doc.pages, list) or not doc.pages:
            raise BlockedError("invalid_pages")
        for page in doc.pages:
            if type(page) is not int or not 1 <= page <= source.page_count:
                raise BlockedError("invalid_pages")
            pdf.insert_pdf(source, from_page=page - 1, to_page=page - 1)
        data: bytes = pdf.tobytes(garbage=4, no_new_id=True)
        return data


def _patch(doc: Document, client: Client, mapping: JSONObject, payload: JSONObject) -> None:
    if not client.allowed(doc.paperless_id, doc.source.owner.username, change=True):
        raise BlockedError("repository_access_denied")
    fields: dict[str, int] = mapping["fields"]
    if fields:
        existing = client.detail(doc.paperless_id).get("custom_fields")
        if not isinstance(existing, list):
            raise BlockedError("unresolved_fields")
        # Paperless replaces the entire custom field array on PATCH.
        preserved: list[JSONObject] = []
        for item in existing:
            if not isinstance(item, dict) or type(item.get("field")) is not int or "value" not in item:
                raise BlockedError("unresolved_fields")
            if item["field"] not in fields.values():
                preserved.append(item)
        payload["custom_fields"] = preserved + [
            {"field": field, "value": doc.headers[key]}
            for key, field in fields.items()
            if doc.headers.get(key) is not None
        ]
    client.update(doc.paperless_id, payload)


def _project(  # noqa: C901, PLR0912, PLR0915 -- pre-existing; see GUARDRAILS_TODO.md
    doc: Document, job: Projection, client: Client, mapping: JSONObject, recovery_task: str | None = None
) -> str:
    owner = doc.source.owner
    if not owner.is_active or not owner.has_perm("documents.change_document"):
        raise BlockedError("owner_access_denied")
    try:
        payload = {
            "document_type": mapping["types"][doc.doc_type],
            "correspondent": mapping["vendors"][doc.vendor],
        }
    except KeyError:
        raise BlockedError("unmapped_identity") from None
    parents = doc.source.documents.filter(active=False, paperless_id__isnull=False)
    for parent in parents:
        if not (
            client.allowed(parent.paperless_id, owner.username)
            and client.allowed(parent.paperless_id, owner.username, change=True)
        ):
            raise BlockedError("repository_access_denied")
    if not doc.paperless_id:
        operators = mapping.get("operators")
        if operators is not None and type(operators.get(owner.username)) is not int:
            raise BlockedError("unmapped_operator")
        if operators is not None:
            operator = operators[owner.username]
            identity = client._json("GET", f"users/{operator}/")
            if (
                not isinstance(identity, dict)
                or identity.get("username") != owner.username
                or type(identity.get("id")) is not int
                or identity["id"] != operator
                or identity.get("is_active") is not True
            ):
                raise BlockedError("unmapped_operator")
        task_id = job.task_id or recovery_task
        if not task_id:
            # A prior revision may have reached Paperless even without returning a task ID.
            prior = Projection.objects.filter(document=doc, revision__lt=job.revision)
            if prior.filter(
                Q(state="Running")
                | ~Q(task_id="")
                | Q(error__in=["upload_uncertain", "duplicate", "trash", "projection_failed"])
            ).exists():
                raise BlockedError("reconcile_prior_upload")
            pdf = _derived(doc)
            try:
                job.task_id = client.upload(pdf, f"lab-{doc.pk}.pdf")
            except PaperlessError as exc:
                if str(exc) in ("duplicate", "trash"):
                    raise
                raise BlockedError("upload_uncertain") from None
            return "Pending"
        result = client.task(task_id)
        if result["status"] == "pending":
            if recovery_task:
                raise BlockedError("recovery_task_pending")
            return "Pending"
        if result["status"] != "success":
            raise BlockedError(result["error"] or "task_failed")
        created_id = result["document_id"]
        if client.original(created_id) != _derived(doc):
            raise BlockedError("original_mismatch")
        if recovery_task and client.detail(created_id).get("original_file_name") != f"lab-{doc.pk}.pdf":
            raise BlockedError("submission_mismatch")
        # Serialize competing claims even when no mapping row exists yet.
        lock_paperless_document(created_id)
        if Document.objects.filter(paperless_id=created_id).exists():
            raise BlockedError("already_linked")
        job.task_id = task_id
        if operators is not None:
            # The lab API accepts grants only after upload. Never change grants
            # on backfilled records or on a task whose bytes cannot be verified.
            permissions = client.detail(created_id).get("permissions")
            if not isinstance(permissions, dict):
                raise BlockedError("unresolved_permissions")
            if all(permissions.get(key) == {"users": [], "groups": []} for key in ("view", "change")):
                grant = {"users": [operator]}
                client.update(created_id, {"set_permissions": {"view": grant, "change": grant}})
        doc.paperless_id = created_id
    else:
        projected = doc.projection_set.exclude(task_id="").exists()
        expected = _derived(doc) if projected else source_bytes(doc.source)
        if client.original(doc.paperless_id) != expected:
            raise BlockedError("original_mismatch")
    _patch(doc, client, mapping, payload)
    return "Synced"


def _finish(
    job: Projection, doc: Document, client: Client, mapping: JSONObject, recovery_task: str | None = None
) -> None:
    if not doc.active or doc.revision != job.revision or doc.state != "Indexed":
        job.state = "Stale"
    else:
        try:
            job.state = _project(doc, job, client, mapping, recovery_task)
            if job.state == "Pending" and job.attempts >= MAX_ATTEMPTS:
                raise BlockedError("attempt_limit")
        except (BlockedError, PaperlessError) as exc:
            job.state, job.error = "Failed", str(exc)
        except (ValueError, RuntimeError, fitz.mupdf.FzErrorBase):
            job.state, job.error = "Failed", "projection_failed"
        doc.sync_state = job.state
        doc.save(update_fields=["paperless_id", "sync_state"])
    job.save(update_fields=["attempts", "task_id", "state", "error"])


@transaction.atomic
def recover(pk: UUID | str, client: Client, mapping: JSONObject, task_id: str | None = None) -> Projection:
    # Match the editor's lock order. Do not steal a live worker's claim.
    doc = Document.objects.select_for_update(of=("self",), skip_locked=True).filter(projection__pk=pk).first()
    if not doc:
        raise BlockedError("unknown_or_busy_projection")
    job = Projection.objects.select_for_update().get(pk=pk)
    if (
        job.state not in ("Failed", "Running")
        or not doc.active
        or doc.revision != job.revision
        or doc.state != "Indexed"
    ):
        raise BlockedError("not_current_or_retryable")
    if task_id and (doc.paperless_id or job.task_id):
        raise BlockedError("cannot_replace_mapping")
    if not (job.task_id or doc.paperless_id or task_id):
        raise BlockedError("known_task_required")
    before = {"state": job.state, "error": job.error, "attempts": job.attempts}
    job.attempts += 1
    job.error = ""
    _finish(job, doc, client, mapping, task_id)
    if task_id and not job.task_id:
        # An unverified candidate cannot clear the prior upload uncertainty.
        raise BlockedError(job.error)
    Event.objects.create(
        source=doc.source,
        document=doc,
        actor="sync_lab",
        action="Reconcile",
        before=before,
        after={"projection": str(pk), "state": job.state, "error": job.error, "attempts": job.attempts},
    )
    return job


def _process(pk: UUID, attempts: int, client: Client, mapping: JSONObject) -> None:
    # Commit the claim before external I/O. A crash leaves Running for manual
    # reconciliation rather than implicitly retrying a possibly accepted POST.
    claimed = Projection.objects.filter(pk=pk, state="Pending", attempts=attempts).update(
        state="Running", attempts=F("attempts") + 1, error=""
    )
    if not claimed:
        return
    with transaction.atomic():
        doc = Document.objects.select_for_update(of=("self",)).get(projection__pk=pk)
        job = Projection.objects.select_for_update().get(pk=pk)
        if job.state == "Running" and job.attempts == attempts + 1:
            _finish(job, doc, client, mapping)


def sync_once() -> None:
    client, mapping = _configuration()
    pending = Projection.objects.filter(state="Pending").order_by("created_at")
    for pk, attempts in list(pending.values_list("pk", "attempts")):
        _process(pk, attempts, client, mapping)
