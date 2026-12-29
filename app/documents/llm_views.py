from uuid import UUID

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseBase
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from .access import editable, visible
from .llm import current
from .models import Event
from .processing import MODEL_VERSION, grouping_hash
from .types import AuthenticatedHttpRequest


@login_required
@require_POST
@transaction.atomic
def retry_model(request: AuthenticatedHttpRequest, pk: UUID) -> HttpResponseBase:
    if not settings.LAB_STANDALONE:
        raise Http404
    doc = get_object_or_404(visible(request.user).select_for_update(), pk=pk)
    if not editable(doc, request.user):
        raise PermissionDenied
    job = (
        doc.model_jobs.select_for_update()
        .filter(revision=doc.revision, grouping=grouping_hash(doc), prompt=MODEL_VERSION, state="Failed")
        .first()
    )
    if not job or request.POST.get("revision") != str(doc.revision) or not current(job, doc):
        return HttpResponse("Extraction status changed. Refresh the document.", status=409)
    Event.objects.create(
        actor=request.user.username,
        action="Retry model",
        source=doc.source,
        document=doc,
        before={"attempts": job.attempts, "error": job.error},
        after={"revision": doc.revision},
    )
    job.state, job.error, job.attempts, job.available = "Pending", "", 0, timezone.now()
    job.save(update_fields=["state", "error", "attempts", "available"])
    return redirect("review", pk=pk)
