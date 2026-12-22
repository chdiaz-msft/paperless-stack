from __future__ import annotations

import csv
import json
from collections.abc import Iterable, Iterator
from decimal import Decimal
from io import StringIO
from typing import TYPE_CHECKING, Any, TypeAlias, TypedDict

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured
from django.core.paginator import Paginator
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Prefetch, Q, QuerySet
from django.http import HttpResponseBase, JsonResponse, StreamingHttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from .access import visible
from .models import Document, Line, POReference
from .processing import NUMERIC, ROW_FIELDS
from .types import AnyUser, AuthenticatedHttpRequest, JSONObject


class _Proposal(TypedDict):
    has_proposal: bool


if TYPE_CHECKING:
    from django_stubs_ext import WithAnnotations

    ResultDocument: TypeAlias = WithAnnotations[Document, _Proposal]


def product_rows(product: str | None) -> QuerySet[Line]:
    rows = Line.objects.all()
    if product:
        rows = rows.filter(
            Q(cells__INTERNAL_PRODUCT_NUMBER__icontains=product) | Q(cells__VENDOR_ITEM_NUMBER__icontains=product)
        )
    return rows


def amount_field(label: str) -> forms.Field:
    field = Document._meta.get_field("total_amount").formfield(label=label, required=False)
    if field is None:
        raise ImproperlyConfigured("Document.total_amount has no form field")
    return field


class Filters(forms.Form):
    po = forms.CharField(label="PO number", required=False)
    mode = forms.ChoiceField(
        label="PO match",
        required=False,
        choices=[
            ("exact", "Exact"),
            ("partial", "Partial (contains)"),
        ],
    )
    vendor = forms.CharField(required=False)
    type = forms.CharField(label="Document type", required=False)
    doc_id = forms.CharField(label="Invoice / document ID", required=False)
    bol = forms.CharField(label="BOL number", required=False)
    shipment = forms.CharField(label="Shipment number", required=False)
    product = forms.CharField(label="Product in line items (product or vendor item ID)", required=False)
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    amount_min = amount_field("Minimum amount")
    amount_max = amount_field("Maximum amount")
    state = forms.ChoiceField(
        required=False,
        choices=[
            ("", "All states"),
            ("Needs review", "Needs review"),
            ("Indexed", "Indexed"),
            ("Failed", "Failed"),
            ("Processing", "Processing"),
        ],
    )
    issue = forms.CharField(label="Issue (exact)", required=False, strip=False)
    sync = forms.CharField(label="Sync status", required=False)

    def clean(self) -> dict[str, Any] | None:
        values = super().clean()
        if values is None:
            return None
        for lower, upper in (("date_from", "date_to"), ("amount_min", "amount_max")):
            start, end = values.get(lower), values.get(upper)
            if start is not None and end is not None and start > end:
                self.add_error(upper, "Must be at least the lower bound.")
        return values

    def documents(self, user: AnyUser) -> QuerySet[ResultDocument]:
        if not self.is_valid():
            return Document.objects.annotate(has_proposal=Q(candidate__isnull=False)).none()
        values = self.cleaned_data
        lookups = {
            "po": "links__key__contains" if values["mode"] == "partial" else "links__key",
            "vendor": "vendor__icontains",
            "type": "doc_type__iexact",
            "date_from": "doc_date__gte",
            "date_to": "doc_date__lte",
            "amount_min": "total_amount__gte",
            "amount_max": "total_amount__lte",
            "state": "state",
            "sync": "sync_state__iexact",
        }
        predicates = {lookup: values[name] for name, lookup in lookups.items() if values[name] not in (None, "")}
        headers = {
            key: values[name]
            for name, key in (("doc_id", "DOC_ID"), ("bol", "BOL_NUMBER"), ("shipment", "SHIPMENT_NO"))
            if values[name]
        }
        if headers:
            predicates["headers__contains"] = headers
        if values["issue"]:
            predicates["issues__contains"] = [values["issue"]]
        if values["product"]:
            predicates["pk__in"] = product_rows(values["product"]).order_by().values("document_id")
        return (
            visible(user)
            .filter(**predicates)
            .distinct()
            .order_by("-created_at", "pk")
            .select_related("source")
            .prefetch_related(Prefetch("links", queryset=POReference.objects.order_by("pk")))
            .annotate(has_proposal=Q(candidate__isnull=False))
            .defer("source__data", "source__analysis", "candidate")
        )


def related(doc: Document, user: AnyUser) -> list[dict[str, str]]:
    docs = visible(user)
    keys = dict(docs.filter(pk=doc.pk, links__isnull=False).values_list("links__key", "links__reviewed"))
    if not keys:
        return []
    matches = (
        docs.exclude(pk=doc.pk)
        .filter(links__key__in=keys)
        .distinct()
        .order_by("-created_at", "pk")
        .prefetch_related("links")
        .select_related("source")
        .only("doc_type", "state", "pages", "source__filename")
    )
    result: list[dict[str, str]] = []
    for other in matches:
        shared: list[str] = []
        for link in other.links.all():
            if link.key in keys:
                confirmed = keys[link.key] and link.reviewed and doc.state == other.state == "Indexed"
                shared.append(link.key if confirmed else f"{link.key} (provisional)")
        pages = ", ".join(map(str, other.pages))
        result.append(
            {
                "url": reverse("review", args=[other.pk]),
                "title": (
                    f"{other.doc_type} · {other.source.filename} · pp. {pages} · "
                    f"PO {', '.join(sorted(shared))} · {other.state}"
                ),
            }
        )
    return result


@login_required
@require_GET
def search(request: AuthenticatedHttpRequest) -> HttpResponseBase:
    filters = Filters(request.GET)
    docs = filters.documents(request.user)
    product = filters.cleaned_data.get("product")
    rows = product_rows(product).only("document_id", "position")
    if not product:
        rows = rows[:1]
    docs = docs.prefetch_related(Prefetch("lines", queryset=rows, to_attr="matching_rows"))
    page = Paginator(docs, 25).get_page(request.GET.get("page"))
    po = filters.cleaned_data.get("po")
    for doc in page:
        for link in doc.links.all():
            # Transient flag read by search.html only; never saved.
            link.matched = po and (po in link.key if filters.cleaned_data["mode"] == "partial" else po == link.key)  # type: ignore[attr-defined]  # template-only flag
    return render(request, "search.html", {"filters": filters, "page": page})


def _decimal(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def _records(documents: QuerySet[ResultDocument]) -> Iterator[JSONObject]:
    for doc in documents.prefetch_related("lines").iterator(chunk_size=25):
        links = [
            {
                "key": link.key,
                "origin": link.origin,
                "page": link.page,
                "reviewed": link.reviewed,
                "provisional": not link.reviewed or doc.state != "Indexed",
            }
            for link in doc.links.all()
        ]
        yield {
            "document_id": doc.pk,
            "source_id": doc.source_id,
            "source_sha256": doc.source.sha256,
            "source_state": doc.source.state,
            "filename": doc.source.filename,
            "pages": doc.pages,
            "revision": doc.revision,
            "grouping_revision": doc.grouping_revision,
            "state": doc.state,
            "issues": doc.issues,
            "extraction_issues": doc.extraction_issues,
            "has_proposal": doc.has_proposal,
            "sync_state": doc.sync_state,
            "provisional": doc.state != "Indexed",
            "doc_type": doc.doc_type,
            "vendor": doc.vendor,
            "doc_date": doc.doc_date,
            "total_amount": _decimal(doc.total_amount),
            "headers": doc.headers,
            "evidence": doc.evidence,
            "links": [link["key"] for link in links],
            "po_links": links,
            "rows": [
                {
                    "id": line.pk,
                    "position": line.position,
                    "page": line.page,
                    "pages": line.pages,
                    "cells": line.cells,
                    "run_id": line.run_id,
                    "reviewed": line.reviewed,
                    "evidence": line.evidence,
                    "parents": line.parents,
                    "overrides": line.overrides,
                    "typed": {key: _decimal(getattr(line, key.lower())) for key in sorted(NUMERIC)},
                }
                for line in doc.lines.all()
            ],
        }


def _json(records: Iterable[JSONObject]) -> Iterator[str]:
    yield "["
    for index, record in enumerate(records):
        if index:
            yield ","
        yield json.dumps(record, cls=DjangoJSONEncoder)
    yield "]"


def _spreadsheet_text(value: object) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, cls=DjangoJSONEncoder, ensure_ascii=False)
    # Quoting delimiters alone doesn't prevent formula execution or numeric coercion.
    return "'" + str(value)


def _csv(records: Iterable[JSONObject]) -> Iterator[str]:
    fields = (
        "document_id",
        "source_id",
        "source_sha256",
        "source_state",
        "filename",
        "pages",
        "revision",
        "grouping_revision",
        "state",
        "issues",
        "extraction_issues",
        "has_proposal",
        "sync_state",
        "provisional",
        "doc_type",
        "vendor",
        "doc_date",
        "total_amount",
        "headers",
        "evidence",
        "links",
        "po_links",
    )
    header_ids = ("DOC_ID", "BOL_NUMBER", "SHIPMENT_NO")
    row_fields = (
        "id",
        "position",
        "page",
        "pages",
        "run_id",
        "reviewed",
        "evidence",
        "parents",
        "overrides",
        "typed",
        "cells",
    )
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)

    def write(values: Iterable[object]) -> str:
        buffer.seek(0)
        buffer.truncate()
        writer.writerow(values)
        return buffer.getvalue()

    yield write([*fields, "PO_NUMBER", *header_ids, *("row_" + key for key in row_fields), *ROW_FIELDS])
    for record in records:
        base = [record[key] for key in fields]
        base.append(", ".join(record["links"]))
        base.extend(record["headers"].get(key) for key in header_ids)
        for row in record["rows"] or [{}]:
            values = base + [row.get(key) for key in row_fields]
            values.extend(row.get("cells", {}).get(key) for key in ROW_FIELDS)
            yield write(map(_spreadsheet_text, values))


@login_required
@require_GET
def export(request: AuthenticatedHttpRequest) -> HttpResponseBase:
    filters = Filters(request.GET)
    if not filters.is_valid():
        return JsonResponse({"errors": filters.errors}, status=400)
    fmt = request.GET.get("format", "json")
    if fmt not in ("json", "csv"):
        return JsonResponse({"errors": {"format": ["Choose JSON or CSV."]}}, status=400)
    records = _records(filters.documents(request.user))
    return StreamingHttpResponse(
        _csv(records) if fmt == "csv" else _json(records),
        content_type="text/csv; charset=utf-8" if fmt == "csv" else "application/json",
        headers={"Content-Disposition": f'attachment; filename="documents.{fmt}"', "Cache-Control": "no-store"},
    )
