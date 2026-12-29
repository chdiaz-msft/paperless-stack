"""Manual accounts-payable follow-up; never changes an invoice's review or payment state."""

from typing import TYPE_CHECKING, ClassVar
from uuid import UUID, uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse, HttpResponseBase
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods
from typing_extensions import override

from .access import editable, visible
from .ap_exception_models import APException, APExceptionNote
from .models import Document, Source
from .types import AuthenticatedHttpRequest, JSONObject

if TYPE_CHECKING:
    BaseExceptionForm = forms.ModelForm[APException]
else:
    BaseExceptionForm = forms.ModelForm


class ExceptionForm(BaseExceptionForm):
    currency = forms.RegexField(
        regex=r"\A[A-Za-z]{3}\Z",
        max_length=3,
        required=False,
        label="Currency (e.g. USD)",
        error_messages={"invalid": "Enter a three-letter currency code."},
    )

    class Meta:
        model = APException
        fields = ("reason", "details", "owner", "follow_up", "disputed_amount", "currency")
        labels: ClassVar = {
            "owner": "Next action owner (person or team)",
            "details": "What needs action?",
            "follow_up": "Follow-up date",
            "disputed_amount": "Disputed amount (optional)",
        }
        widgets: ClassVar = {
            "follow_up": forms.DateInput(attrs={"type": "date"}),
            "details": forms.Textarea(attrs={"rows": 3, "cols": 26}),
        }

    @override
    def clean(self) -> JSONObject:
        cleaned = super().clean() or {}
        currency = cleaned.get("currency", "").upper()
        amount = cleaned.get("disputed_amount")
        if amount is not None and not currency:
            self.add_error("currency", "Enter the currency of the disputed amount.")
        if currency and amount is None:
            self.add_error("disputed_amount", "Enter an amount or leave both fields blank.")
        cleaned["currency"] = currency
        return cleaned


class UpdateForm(ExceptionForm):
    note = forms.CharField(max_length=4000, label="Update note", widget=forms.Textarea(attrs={"rows": 2, "cols": 26}))


class ResolutionForm(forms.Form):
    outcome = forms.ChoiceField(label="Resolution", choices=[("", "Select an outcome"), *APException.Outcome.choices])
    note = forms.CharField(
        max_length=4000, label="Resolution note", widget=forms.Textarea(attrs={"rows": 2, "cols": 26})
    )


def _invoice(request: AuthenticatedHttpRequest, pk: UUID, *, creating: bool = False) -> Document:
    docs = visible(request.user)
    if creating:
        docs = docs.filter(doc_type="Invoice")
    if request.method == "POST":
        # Take locks in the same order as extraction review and regrouping.
        candidate = get_object_or_404(docs.only("source_id"), pk=pk)
        source = Source.objects.select_for_update().defer("data", "analysis").get(pk=candidate.source_id)
        doc = get_object_or_404(docs.select_for_update(), pk=pk)
        doc.source = source
    else:
        doc = get_object_or_404(docs.select_related("source").defer("source__data", "source__analysis"), pk=pk)
    if (creating or request.method == "POST") and not editable(doc, request.user):
        raise PermissionDenied
    return doc


def _current(request: AuthenticatedHttpRequest, doc: Document) -> bool:
    return str(doc.revision) == request.POST.get("invoice_revision") and str(doc.source.revision) == request.POST.get(
        "source_revision"
    )


def _conflict(request: AuthenticatedHttpRequest) -> HttpResponse:
    return render(request, "ap_exception_conflict.html", status=409)


@login_required
@require_GET
@never_cache
def exception_list(request: AuthenticatedHttpRequest) -> HttpResponseBase:
    cases = APException.objects.filter(invoice__in=visible(request.user))
    counts = cases.aggregate(
        waiting=Count("id", filter=Q(resolved_at__isnull=True)),
        resolved=Count("id", filter=Q(resolved_at__isnull=False)),
        expected=Count("id", filter=Q(outcome=APException.Outcome.EXPECTED)),
    )
    resolved = request.GET.get("status") == "resolved"
    rows = (
        cases.filter(resolved_at__isnull=not resolved)
        .select_related("invoice__source")
        .defer("invoice__source__data", "invoice__source__analysis")
        .order_by("-resolved_at" if resolved else "follow_up", "pk")
    )
    return render(
        request,
        "ap_exception_list.html",
        {"counts": counts, "resolved": resolved, "page": Paginator(rows, 40).get_page(request.GET.get("page"))},
    )


def _creation_id(token: str, invoice: Document) -> UUID | None:
    try:
        return UUID(signing.loads(token, salt=f"open-ap-exception:{invoice.pk}"))
    except (signing.BadSignature, ValueError):
        return None


@login_required
@require_http_methods(["GET", "POST"])
@never_cache
@transaction.atomic
def exception_create(request: AuthenticatedHttpRequest, pk: UUID) -> HttpResponseBase:
    doc = _invoice(request, pk, creating=True)
    form = ExceptionForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        token = request.POST.get("creation_token", "")
        case_id = _creation_id(token, doc)
        if not _current(request, doc) or case_id is None or APException.objects.filter(pk=case_id).exists():
            return _conflict(request)
        if form.is_valid():
            case = form.save(commit=False)
            case.pk, case.invoice, case.opened_by = case_id, doc, request.user.get_username()
            case.save(force_insert=True)
            messages.success(request, "Exception opened for follow-up.")
            return redirect("ap_exception_detail", pk=case.pk)
    else:
        token = signing.dumps(str(uuid4()), salt=f"open-ap-exception:{doc.pk}")
    return render(
        request,
        "ap_exception_detail.html",
        {"doc": doc, "form": form, "token": token},
        status=400 if form.is_bound else 200,
    )


def _save_change(
    request: AuthenticatedHttpRequest,
    case: APException,
    form: UpdateForm | ResolutionForm,
) -> HttpResponseBase:
    if isinstance(form, ResolutionForm):
        case.resolved_at = timezone.now()
        case.outcome = form.cleaned_data["outcome"]
    case.revision += 1
    case.save()
    APExceptionNote.objects.create(
        exception=case, revision=case.revision, actor=request.user.get_username(), text=form.cleaned_data["note"]
    )
    messages.success(request, "Exception resolved." if case.resolved_at else "Follow-up updated.")
    return redirect("ap_exception_detail", pk=case.pk)


@login_required
@require_http_methods(["GET", "POST"])
@never_cache
@transaction.atomic
def exception_detail(request: AuthenticatedHttpRequest, pk: UUID) -> HttpResponseBase:
    candidate = get_object_or_404(APException.objects.only("invoice_id"), pk=pk)
    doc = _invoice(request, candidate.invoice_id)
    posting = request.method == "POST"
    cases = APException.objects.select_for_update() if posting else APException.objects.all()
    case = get_object_or_404(cases, pk=pk, invoice=doc)
    action = request.POST.get("action")
    form = UpdateForm(request.POST if posting and action == "update" else None, instance=case)
    resolution = ResolutionForm(request.POST if posting and action == "resolve" else None, auto_id="resolve_%s")
    if posting:
        if case.resolved_at or not _current(request, doc) or request.POST.get("revision") != str(case.revision):
            return _conflict(request)
        if action not in ("update", "resolve"):
            return HttpResponse("Unknown exception action.", status=400)
        submitted = form if action == "update" else resolution
        if submitted.is_valid():
            return _save_change(request, case, submitted)
        case.refresh_from_db()
    can_edit = not case.resolved_at and editable(doc, request.user)
    return render(
        request,
        "ap_exception_detail.html",
        {"case": case, "doc": doc, "form": form if can_edit else None, "resolution": resolution, "action": action},
        status=400 if posting else 200,
    )
