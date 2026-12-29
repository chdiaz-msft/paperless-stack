"""Read-only comparisons of reviewed purchasing records, scoped to the reader's library."""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.db.models import Count, QuerySet
from django.db.models.fields.json import KT
from django.db.models.functions import Lower, Trim
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .access import editable, visible
from .extraction import PLACEHOLDERS
from .models import Document, Line
from .types import AuthenticatedHttpRequest

IDS = ("INTERNAL_PRODUCT_NUMBER", "VENDOR_ITEM_NUMBER")
CURRENCY_CODE_LENGTH = 3


def number(value: Decimal | None, *, money: bool = False) -> str:
    if value is None:
        return "—"
    whole, _, fraction = format(value, "f").partition(".")
    fraction = fraction.rstrip("0").ljust(2 if money else 0, "0")
    return f"{whole}.{fraction}" if fraction else whole


def text(line: Line, key: str) -> str:
    value = line.cells.get(key)
    return value.strip() if isinstance(value, str) and value.strip().upper() not in PLACEHOLDERS else ""


@dataclass
class Entry:
    line: Line
    doc: Document

    @property
    def identifiers(self) -> dict[str, str]:
        return {key: value for key in IDS if (value := text(self.line, key))}

    @property
    def label(self) -> str:
        return " / ".join(self.identifiers.values()) or text(self.line, "DESCRIPTION") or "Unidentified item"

    @property
    def uom(self) -> str:
        return text(self.line, "UOM").upper()

    @property
    def currency(self) -> str:
        code = text(self.line, "CURRENCY").upper()
        return code if len(code) == CURRENCY_CODE_LENGTH and code.isascii() and code.isalpha() else ""

    @property
    def qty(self) -> Decimal | None:
        return self.line.ordered_quantity if self.doc.doc_type == "Purchase Order" else self.line.invoiced_quantity

    @property
    def values(self) -> str:
        return (
            f"{number(self.qty)} {self.uom or '(unit unknown)'} at {number(self.line.unit_price, money=True)}"
            f" · line {number(self.line.line_amount, money=True)} {self.currency or '(currency unknown)'}"
        )

    @property
    def pages(self) -> list[int]:
        return [page for page in self.doc.pages if page == self.line.page or page in self.line.pages]


def entries(doc: Document) -> list[Entry]:
    rows = list(doc.lines.all())
    return [Entry(row, doc) for row in rows] if all(row.reviewed for row in rows) else []


def single_key(doc: Document) -> str:
    links = list(doc.links.all())
    return links[0].key if len(links) == 1 and links[0].reviewed else ""


class IdIndex:
    """Candidates share a same-kind identifier, or lack a common identifier namespace."""

    def __init__(self, rows: list[Entry]) -> None:
        self.by_id: defaultdict[tuple[str, str], set[int]] = defaultdict(set)
        self.by_fields: defaultdict[frozenset[str], set[int]] = defaultdict(set)
        for i, row in enumerate(rows):
            ids = row.identifiers
            for pair in ids.items():
                self.by_id[pair].add(i)
            self.by_fields[frozenset(ids)].add(i)

    def candidates(self, row: Entry) -> set[int]:
        ids = row.identifiers
        found: set[int] = set()
        for pair in ids.items():
            found.update(self.by_id.get(pair, ()))
        for fields, indices in self.by_fields.items():
            if fields.isdisjoint(ids):
                found.update(indices)
        return found


def consistent(left: Entry, right: Entry) -> bool:
    a, b = left.identifiers, right.identifiers
    common = a.keys() & b.keys()
    return bool(common) and all(a[k] == b[k] for k in common)


@dataclass
class Matches:
    pairs: dict[int, int] = field(default_factory=dict)
    unclear_po: set[int] = field(default_factory=set)
    unclear_bill: set[int] = field(default_factory=set)


def match(order: list[Entry], bill: list[Entry]) -> Matches:
    orders, bills = IdIndex(order), IdIndex(bill)
    result = Matches()
    for j, row in enumerate(bill):
        possible = orders.candidates(row)
        if len(possible) == 1:
            i = next(iter(possible))
            if consistent(order[i], row) and bills.candidates(order[i]) == {j}:
                result.pairs[i] = j
                continue
        if possible or not row.identifiers:
            result.unclear_bill.add(j)
            result.unclear_po.update(possible)
    return result


@dataclass
class History:
    records: list[Entry] = field(default_factory=list)
    check_docs: list[Document] = field(default_factory=list)
    uncertain: bool = False


def history_for(
    invoice: Document, key: str, order: list[Entry], others: list[Document]
) -> tuple[list[History], list[Document]]:
    history = [History() for _ in order]
    unresolved = []
    for doc in others:
        if invoice.doc_date and doc.doc_date and doc.doc_date > invoice.doc_date:
            continue
        bill = entries(doc)
        if (
            not bill
            or single_key(doc) != key
            or doc.vendor != invoice.vendor
            or not invoice.doc_date
            or not doc.doc_date
            or doc.doc_date == invoice.doc_date
        ):
            unresolved.append(doc)
            continue
        matches = match(order, bill)
        for i in matches.unclear_po:
            history[i].uncertain = True
            history[i].check_docs.append(doc)
        for i, j in matches.pairs.items():
            history[i].records.append(bill[j])
    return history, unresolved


def possible_repeats(docs: QuerySet[Document], invoice: Document, prior: list[Document]) -> list[Document]:
    relevant = [
        invoice,
        *(doc for doc in prior if not (doc.doc_date and invoice.doc_date and doc.doc_date > invoice.doc_date)),
    ]
    ids = [doc.pk for doc in relevant]
    keyed = docs.filter(doc_type="Invoice").annotate(v=Lower(Trim("vendor")), n=Lower(Trim(KT("headers__DOC_ID"))))
    numbers = (
        keyed.filter(v=keyed.filter(pk=invoice.pk).values("v")[:1], n__in=keyed.filter(pk__in=ids).values("n"))
        .exclude(n="")
        .values("n")
        .annotate(count=Count("pk"))
        .filter(count__gt=1)
        .values("n")
    )
    repeated = set(keyed.filter(pk__in=ids, n__in=numbers).values_list("pk", flat=True))
    return [doc for doc in relevant if doc.pk in repeated]


@dataclass
class Comparison:
    po: Entry | None
    bill: Entry | None
    status: str
    delta: Decimal | None = None  # PO line amount less current invoice line amount.
    price_delta: Decimal | None = None  # Billed less agreed per unit.
    prior: History = field(default_factory=History)
    cumulative: str = "Not comparable"

    @property
    def amount_difference(self) -> str:
        return number(self.delta, money=True)

    @property
    def price_difference(self) -> str:
        return number(self.price_delta, money=True)


def balance(po: Entry, current: Entry | None, prior: History) -> str:
    bills = [*prior.records, *([current] if current else [])]
    if prior.uncertain or po.qty is None or po.qty < 0 or not po.uom:
        return "Cannot establish cumulative quantity"
    total = Decimal(0)
    for entry in bills:
        qty = entry.qty
        if entry.uom != po.uom or qty is None or qty < 0:
            return "Cannot establish cumulative quantity"
        total += qty
    difference = po.qty - total
    if not difference:
        return f"{number(total)} {po.uom} billed · ordered quantity reached"
    direction = "not yet billed" if difference > 0 else "above order"
    return f"{number(total)} {po.uom} billed · {number(abs(difference))} {po.uom} {direction}"


def paired(po: Entry, bill: Entry) -> Comparison:
    row = Comparison(po, bill, "Matched item")
    if not po.uom or po.uom != bill.uom or not po.currency or po.currency != bill.currency:
        row.status = "Check unit or currency"
        return row
    if po.line.unit_price is not None and bill.line.unit_price is not None:
        row.price_delta = bill.line.unit_price - po.line.unit_price
    if po.line.line_amount is not None and bill.line.line_amount is not None:
        row.delta = po.line.line_amount - bill.line.line_amount
    if row.price_delta:
        row.status = "Unit price differs"
    elif row.price_delta is None or row.delta is None or bill.qty is None or po.qty is None:
        row.status = "Check missing values"
    elif po.qty != bill.qty:
        row.status = "Quantity differs on this invoice"
    elif row.delta:
        row.status = "Line amount differs"
    return row


def compare(
    order: list[Entry], bill: list[Entry], history: list[History], *, uncertain_dates_or_links: bool
) -> list[Comparison]:
    matches = match(order, bill)
    result = []
    for i, po in enumerate(order):
        if i in matches.unclear_po or not po.identifiers:
            result.append(Comparison(po, None, "Check item identifiers"))
            continue
        if i in matches.pairs:
            row = paired(po, bill[matches.pairs[i]])
        else:
            row = Comparison(po, None, "Not billed on this invoice", po.line.line_amount if po.currency else None)
        row.prior = history[i]
        row.prior.uncertain |= uncertain_dates_or_links
        row.cumulative = balance(po, row.bill, row.prior)
        result.append(row)
    paired_bills = set(matches.pairs.values())
    for j, entry in enumerate(bill):
        if j not in paired_bills:
            if j in matches.unclear_bill:
                result.append(Comparison(None, entry, "Check item identifiers"))
            else:
                amount = entry.line.line_amount
                delta = -amount if amount is not None and entry.currency else None
                result.append(Comparison(None, entry, "Billed item not on this PO", delta))
    return result


def totals(invoice: Document, po: Document, rows: list[Comparison], currency: str) -> dict[str, str]:
    if not currency or po.total_amount is None or invoice.total_amount is None:
        return {}
    difference = po.total_amount - invoice.total_amount
    summary = {"header_difference": f"{number(difference, money=True)} {currency}"}
    if difference <= 0 or not all(row.status in ("Matched item", "Not billed on this invoice") for row in rows):
        return summary
    deltas = [row.delta for row in rows if row.delta is not None]
    if len(deltas) == len(rows) and sum(deltas) == difference:
        summary["explanation"] = (
            f"Items not billed on this invoice account for the {summary['header_difference']} difference."
        )
    return summary


def comparison(invoice: Document, docs: QuerySet[Document]) -> dict[str, object]:
    key = single_key(invoice)
    if not key:
        return {"notice": "Select a single reviewed PO reference before comparing lines."}
    related = list(docs.exclude(pk=invoice.pk).filter(links__key=key).distinct().order_by("doc_date", "pk"))
    orders = [doc for doc in related if doc.doc_type == "Purchase Order"]
    if len(orders) != 1 or single_key(orders[0]) != key:
        return {"key": key, "notice": "No unique, visible indexed purchase order with this reviewed reference."}
    po = orders[0]
    context: dict[str, object] = {"key": key, "po": po}
    if not invoice.vendor or po.vendor != invoice.vendor:
        return {**context, "notice": "Check supplier names before comparing these documents."}
    order, bill = entries(po), entries(invoice)
    if not order or not bill:
        return {**context, "notice": "Both documents need a complete set of reviewed lines."}
    prior_docs = [doc for doc in related if doc.doc_type == "Invoice"]
    repeats = possible_repeats(docs, invoice, prior_docs)
    history, unresolved = history_for(invoice, key, order, [doc for doc in prior_docs if doc not in repeats])
    with localcontext() as ctx:
        ctx.prec = 80
        rows = compare(order, bill, history, uncertain_dates_or_links=bool(unresolved or repeats))
        codes = {entry.currency for entry in (*order, *bill)}
        currency = next(iter(codes)) if len(codes) == 1 else ""
        context.update(totals(invoice, po, rows, currency))
    return {
        **context,
        "po_amount": number(po.total_amount, money=True),
        "invoice_amount": number(invoice.total_amount, money=True),
        "currency": currency,
        "rows": rows,
        "unresolved": unresolved,
        "repeats": repeats,
    }


@login_required
@require_GET
@never_cache
def ap_compare(request: AuthenticatedHttpRequest, pk: UUID) -> HttpResponse:
    docs = (
        visible(request.user)
        .filter(state="Indexed", doc_type__in=("Invoice", "Purchase Order"))
        .prefetch_related("links", "lines")
    )
    invoice = get_object_or_404(
        docs.select_related("source").defer("source__data", "source__analysis"), pk=pk, doc_type="Invoice"
    )
    return render(
        request,
        "ap_compare.html",
        {"invoice": invoice, "can_follow_up": editable(invoice, request.user), **comparison(invoice, docs)},
    )
