from __future__ import annotations

from typing import TYPE_CHECKING, TypeAlias, TypedDict
from uuid import UUID

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import CharField, Count, Min, QuerySet
from django.db.models.fields.json import KT
from django.db.models.functions import Cast, Lower, Trim
from django.http import Http404, HttpResponse, HttpResponseBase, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from .access import repository_grant, visible
from .ap_repeat_models import RepeatDecision
from .models import Document
from .types import AnyUser, AuthenticatedHttpRequest


class _Keys(TypedDict):
    vendor_key: str
    number_key: str


if TYPE_CHECKING:
    from django_stubs_ext import WithAnnotations

    KeyedInvoice: TypeAlias = WithAnnotations[Document, _Keys]


def _invoices(user: AnyUser) -> QuerySet[Document]:
    return (
        visible(user)
        .filter(doc_type="Invoice", state__in=("Indexed", "Needs review"))
        .select_related("source")
        .only(
            "source__filename",
            "source__owner",
            "revision",
            "active",
            "pages",
            "headers",
            "doc_type",
            "vendor",
            "doc_date",
            "total_amount",
            "state",
        )
    )


def _keyed(invoices: QuerySet[Document]) -> QuerySet[KeyedInvoice]:
    return (
        invoices.annotate(vendor_key=Lower(Trim("vendor")), number_key=Lower(Trim(KT("headers__DOC_ID"))))
        .exclude(vendor_key="")
        .filter(number_key__isnull=False)
        .exclude(number_key="")
    )


@login_required
@require_GET
@never_cache
def shortlist(request: AuthenticatedHttpRequest) -> HttpResponseBase:
    groups = (
        _keyed(_invoices(request.user))
        .values("vendor_key", "number_key")
        .annotate(
            source_count=Count("source", distinct=True),
            supplier=Min("vendor"),
            invoice_number=Min(KT("headers__DOC_ID")),
            representative=Min(Cast("pk", CharField())),
        )
        .filter(source_count__gt=1)
        .order_by("vendor_key", "number_key")
    )
    page = Paginator(groups, 25).get_page(request.GET.get("page"))
    return render(request, "ap_repeat.html", {"page": page})


def _matches(invoices: QuerySet[Document], invoice: Document) -> QuerySet[Document]:
    number = invoice.headers.get("DOC_ID")
    if not (invoice.vendor.strip() and isinstance(number, str) and number.strip()):
        return invoices.none()
    # Use the database's case folding on both sides; retain punctuation and leading zeros.
    anchor = _keyed(invoices).filter(pk=invoice.pk)
    return (
        _keyed(invoices)
        .filter(vendor_key=anchor.values("vendor_key")[:1], number_key=anchor.values("number_key")[:1])
        .exclude(source_id=invoice.source_id)
        .order_by("source__filename", "pk")
    )


class _DecisionForm(forms.Form):
    other = forms.UUIDField()
    revision = forms.IntegerField(min_value=1)
    other_revision = forms.IntegerField(min_value=1)
    outcome = forms.ChoiceField(choices=RepeatDecision.Outcome.choices)


def _editable_sources(user: AnyUser, *docs: Document) -> set[UUID]:
    # The same source-wide policy as access.editable, evaluated together for both originals.
    if not user.is_active or not user.has_perms(("documents.view_document", "documents.change_document")):
        return set()
    allowed = {doc.source_id for doc in docs if doc.active and doc.source.owner_id == user.pk}
    linked = Document.objects.filter(source_id__in=allowed, paperless_id__isnull=False).only("source", "paperless_id")
    for item in linked:
        if not (repository_grant(item, user) and repository_grant(item, user, change=True)):
            allowed.discard(item.source_id)
    return allowed


def _pair(invoice: Document, other: Document) -> dict[str, Document | int]:
    first, second = sorted((invoice, other), key=lambda doc: doc.pk)
    return {"first": first, "second": second, "first_revision": first.revision, "second_revision": second.revision}


@transaction.atomic
def _record(request: AuthenticatedHttpRequest, pk: UUID) -> HttpResponseBase:
    form = _DecisionForm(request.POST)
    if not form.is_valid():
        return HttpResponse("Choose a valid decision and reload the invoice pair.", status=400)
    values = form.cleaned_data
    invoices = _invoices(request.user)
    locked = invoices.select_for_update(of=("self",)).filter(pk__in=[pk, values["other"]]).order_by("pk")
    docs = {doc.pk: doc for doc in locked}
    if pk == values["other"] or pk not in docs or values["other"] not in docs:
        raise Http404
    invoice, other = docs[pk], docs[values["other"]]
    if _editable_sources(request.user, invoice, other) != {invoice.source_id, other.source_id}:
        return HttpResponseForbidden("Editing both invoices is required.")
    if (invoice.revision, other.revision) != (values["revision"], values["other_revision"]):
        return HttpResponse("An invoice changed. Reload the pair and compare the current originals.", status=409)
    if not _matches(invoices, invoice).filter(pk=other.pk).exists():
        raise Http404
    decision, _ = RepeatDecision.objects.get_or_create(
        **_pair(invoice, other), defaults={"outcome": values["outcome"], "reviewer": request.user}
    )
    if decision.outcome != values["outcome"]:
        return HttpResponse("A decision already exists for this pair. Reload to see the recorded decision.", status=409)
    return redirect(f"{reverse('ap_repeat', args=[pk])}?other={other.pk}")


@login_required
@require_http_methods(["GET", "POST"])
@never_cache
def review(request: AuthenticatedHttpRequest, pk: UUID) -> HttpResponseBase:
    if request.method == "POST":
        return _record(request, pk)
    invoices = _invoices(request.user)
    invoice = get_object_or_404(invoices, pk=pk)
    matches = _matches(invoices, invoice)
    other: Document | None
    if "other" in request.GET:
        try:
            selected = UUID(request.GET["other"])
        except ValueError as exc:
            raise Http404 from exc
        other = get_object_or_404(matches, pk=selected)
    else:
        other = matches.first()
    pair = _pair(invoice, other) if other else None
    decision = RepeatDecision.objects.select_related("reviewer").filter(**pair).first() if pair else None
    originals = (invoice, other) if other else (invoice,)
    editable = _editable_sources(request.user, *originals)
    return render(
        request,
        "ap_repeat.html",
        {
            "invoice": invoice,
            "matches": matches,
            "other": other,
            "originals": originals,
            "decision": decision,
            "can_edit": invoice.source_id in editable,
            "can_decide": other and {other.source_id, invoice.source_id} <= editable,
            "choices": RepeatDecision.Outcome.choices,
        },
    )
