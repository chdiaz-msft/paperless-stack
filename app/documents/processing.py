import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal, localcontext
from typing import Any
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q, prefetch_related_objects
from django.utils import timezone

from . import extraction
from .llm_models import ModelJob
from .models import Document, Event, Line, POReference, Projection, Run, Source, VendorAlias
from .storage import source_bytes
from .types import JSONObject

ROW_TYPES = ("Purchase Order", "Invoice")
ROW_FIELDS = tuple(k for k in extraction.ROW_FIELDS if k != "RECEIVED_QUANTITY")
NUMERIC = {key for key in ROW_FIELDS if key.endswith("_QUANTITY")} | {
    "UNIT_PRICE",
    "LINE_AMOUNT",
    "DISCOUNT_AMOUNT",
    "DISCOUNT_PERCENT",
    "LINE_WEIGHT",
}
VERSION = "embedded-text-v3/schema-3"
MODEL_VERSION = "gpt-5.4-mini/schema-1"
MAX_ATTEMPTS = 3
LEASE = timedelta(minutes=10)
PERCENT = Decimal(100)


class StaleProposalError(ValueError):
    pass


def snapshot(doc: Document) -> JSONObject:
    lines = list(doc.lines.all())
    return {
        "doc_type": doc.doc_type,
        "headers": doc.headers,
        "state": doc.state,
        "issues": doc.issues,
        "evidence": doc.evidence,
        "pages": doc.pages,
        "po_links": [
            {"key": link.key, "page": link.page, "origin": link.origin, "reviewed": link.reviewed}
            for link in sorted(doc.links.all(), key=lambda link: link.pk)
        ],
        "rows": [dict(line.cells, page=line.page, id=str(line.pk)) for line in lines],
        "row_details": {
            str(line.pk): {
                "position": line.position,
                "pages": line.pages,
                "evidence": line.evidence,
                "overrides": line.overrides,
                "parents": line.parents,
                "reviewed": line.reviewed,
                "run_id": str(line.run_id) if line.run_id else None,
                "confidence": dict.fromkeys(ROW_FIELDS),
            }
            for line in lines
        },
    }


def clean(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > extraction.MAX_FIELD_LENGTH or "\0" in value:
        raise ValueError("Expected text of at most 1,000 characters.")
    return value.strip() or None


def number(value: str | None) -> Decimal | None:
    if value and extraction.TYPED_DECIMAL.fullmatch(value):
        return Decimal(value)
    return None


def _identity(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold()))


def _receiver(value: str) -> bool:
    identity = f" {_identity(value)} "
    return any(
        f" {key} " in identity
        for name in (*settings.LAB_RECEIVER_NAMES, "Synthetic Deploying Organization")
        if (key := _identity(name))
    )


def _vendor(value: str | None) -> tuple[str | None, str | None]:  # noqa: PLR0911 -- pre-existing; see GUARDRAILS_TODO.md
    if not value or extraction.placeholder(value) or not _identity(value):
        return None, None
    if _receiver(value):
        return None, "The receiving organization is not a vendor."
    # Only explicitly provisioned, exact aliases are trusted; never learn from OCR or edits.
    trusted = list(VendorAlias.objects.values_list("alias", "canonical"))
    aliases = {canonical.strip() for alias, canonical in trusted if alias.strip().casefold() == value.casefold()}
    if len(aliases) > 1:
        return None, "Ambiguous vendor alias."
    canonical = clean(aliases.pop()) if aliases else value
    if not canonical or extraction.placeholder(canonical) or not _identity(canonical):
        return None, "Invalid vendor alias."
    if _receiver(canonical):
        return None, "The receiving organization is not a vendor."
    if any(
        alias.strip().casefold() == canonical.casefold() and target.strip() != canonical for alias, target in trusted
    ):
        return None, "Ambiguous vendor alias."
    return canonical, None


def prepare_headers(doc: Document, values: object) -> list[str]:  # noqa: C901 -- pre-existing; see GUARDRAILS_TODO.md
    if doc.doc_type and doc.doc_type not in extraction.REQUIRED:
        raise ValueError("Unsupported document type.")
    required = extraction.REQUIRED.get(doc.doc_type, ("PO_NUMBER", "VENDOR_NAME", "DOC_DATE"))
    if (
        not isinstance(values, dict)
        or set(values) - {"DOC_TYPE"} != set(required)
        or ("DOC_TYPE" in values and values["DOC_TYPE"] != (doc.doc_type or None))
    ):
        raise ValueError("Unexpected fields for this type.")
    headers: dict[str, Any] = {k: clean(values.get(k)) for k in required if k != "PO_NUMBER"}
    keys = values.get("PO_NUMBER", [])
    if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
        raise ValueError("Enter each PO separately.")
    keys = list(dict.fromkeys(v for item in keys if (v := clean(item))))
    if any(not extraction.valid_identifier(key) for key in keys):
        raise ValueError("Invalid PO number. Preserve letters, digits, dashes and underscores.")
    headers["PO_NUMBER"] = keys
    vendor, problem = _vendor(headers["VENDOR_NAME"])
    headers["VENDOR_NAME"] = vendor
    for key in ("DOC_ID", "BOL_NUMBER", "SHIPMENT_NO"):
        if headers.get(key) and not extraction.valid_identifier(headers[key]):
            raise ValueError(f"Invalid {key}.")
    errors = [f"Missing {k}" for k in required if not headers[k]]
    if problem:
        errors.append(problem)
    if not doc.doc_type:
        errors.append("Select a document type.")
    doc.vendor = vendor or ""
    doc.doc_date = None
    if headers["DOC_DATE"]:
        if not extraction.valid_date(headers["DOC_DATE"]):
            raise ValueError("Invalid document date. Use YYYY-MM-DD.")
        doc.doc_date = date.fromisoformat(headers["DOC_DATE"])
    doc.total_amount = number(headers.get("TOTAL_AMOUNT"))
    if headers.get("TOTAL_AMOUNT") and doc.total_amount is None:
        raise ValueError("Invalid total. Use at most 16 integer and 8 decimal digits.")
    doc.headers = headers
    return errors


def _lineage(rows: list[Any], existing: dict[str, Line]) -> list[list[str]]:
    used: set[str] = set()
    sources: list[list[str]] = []
    for row in rows:
        if not isinstance(row, dict) or set(row) - set(extraction.ROW_FIELDS) - {"id", "page", "pages", "parents"}:
            raise ValueError("Unexpected row data.")
        key = row.get("id")
        parents = row.get("parents", [] if key is None else [key])
        if (
            not isinstance(parents, list)
            or any(not isinstance(p, str) or p not in existing for p in parents)
            or len(set(parents)) != len(parents)
            or (key is not None and (not isinstance(key, str) or key not in parents or key in used))
        ):
            raise ValueError("Unknown or repeated row ID.")
        if key:
            used.add(key)
        sources.append(parents)
    counts = Counter(p for ids in sources for p in ids)
    for row, ids in zip(rows, sources, strict=True):
        if (len(ids) > 1 or any(counts[p] > 1 for p in ids)) and (
            "parents" not in row or not set(ROW_FIELDS) <= row.keys()
        ):
            raise ValueError("Assign every resulting cell and parent explicitly for splits and merges.")
    return sources


def _validate_totals(doc: Document, lines: list[Line], table: extraction.TableContext) -> list[str]:
    errors = list(table["issues"])
    currencies = {line.cells["CURRENCY"].upper() for line in lines if line.cells["CURRENCY"]}
    if table["currency"]:
        currencies.add(table["currency"])
    if len(currencies) > 1:
        errors.append("Conflicting row and document currencies.")
    amounts = [line.line_amount for line in lines]
    known = [amount for amount in amounts if amount is not None]
    with localcontext() as context:
        context.prec = 80
        charges = sum(Decimal(item["value"]) for item in table["adjustments"].values())
        if (
            amounts
            and len(known) == len(amounts)
            and doc.total_amount is not None
            and sum(known) + charges != doc.total_amount
        ):
            errors.append("Check line total against charges, tax, freight and rounding.")
    return errors


def _provenance(  # noqa: PLR0913, PLR0917 -- pre-existing; see GUARDRAILS_TODO.md
    doc: Document,
    row: JSONObject,
    key: str,
    cells: dict[str, str | None],
    parents: list[Line],
    run_id: str | None,
    position: int,
    evidence: list[Any] | None,
) -> tuple[dict[str, list[int]], list[str], dict[int, list[str]]]:
    page = row["page"]
    if run_id:
        fields: dict[str, list[int]] = evidence[position - 1] if evidence is not None else {}
        if not isinstance(fields, dict) or any(
            k not in cells
            or not cells[k]
            or not isinstance(ps, list)
            or not ps
            or any(type(p) is not int or p not in doc.pages for p in ps)
            for k, ps in fields.items()
        ):
            raise ValueError("Invalid cell evidence.")
        pages = {page, *(p for ps in fields.values() for p in ps)}
        return fields, [], {p: [f"{run_id}:{position}"] for p in pages}

    retained = parents if any(parent.page == page for parent in parents) else []
    pages = {page, *(p for parent in retained for p in parent.pages)}
    if "pages" in row:
        assigned = row["pages"]
        if (
            not isinstance(assigned, list)
            or page not in assigned
            or any(type(p) is not int or p not in doc.pages for p in assigned)
            or assigned != [p for p in doc.pages if p in assigned]
        ):
            raise ValueError("Assign unique source pages in document order.")
        pages = set(assigned)
    fields = {}
    overrides: list[str] = []
    for field, value in cells.items():
        matches = [parent for parent in retained if parent.cells.get(field) == value]
        refs = {p for parent in matches for p in parent.evidence.get("fields", {}).get(field, [])}
        if refs and refs <= pages:
            fields[field] = [p for p in doc.pages if p in refs]
        elif any(field in parent.overrides for parent in matches) or (
            not matches and (value or any(parent.cells.get(field) for parent in parents))
        ):
            overrides.append(field)
    # Children from one split share coverage; merging preserves the union of printed slots.
    slots = {
        p: sorted({s for parent in retained for s in parent.evidence.get("slots", {}).get(str(p), [])}) or [key]
        for p in pages
    }
    return fields, overrides, slots


def prepare_lines(  # noqa: C901, PLR0912, PLR0915 -- pre-existing; see GUARDRAILS_TODO.md
    doc: Document,
    rows: object,
    *,
    run_id: str | None = None,
    evidence: list[Any] | None = None,
    reviewed: bool = False,
) -> tuple[list[Line], list[str], list[str]]:
    if not isinstance(rows, list) or (rows and doc.doc_type not in ROW_TYPES):
        raise ValueError("Only purchase orders and invoices accept rows.")
    if doc.doc_type not in ROW_TYPES:
        return [], [], []
    if evidence is not None and (not isinstance(evidence, list) or len(evidence) != len(rows)):
        raise ValueError("Incomplete row evidence.")
    # Existing lines are only reachable through a row's "id" or "parents"; skip the
    # query otherwise (e.g. freshly grouped documents) to avoid an N+1 in group().
    linked = any(isinstance(row, dict) and {"id", "parents"} & row.keys() for row in rows)
    existing = {str(line.pk): line for line in doc.lines.all()} if linked else {}
    sources = _lineage(rows, existing)
    errors: list[str] = []
    missing: list[str] = []
    lines: list[Line] = []
    table = extraction.table_context(doc.source.analysis, doc.pages)
    coverage: defaultdict[str, set[str]] = defaultdict(set)
    printed: set[str] = set()
    quantity = "ORDERED_QUANTITY" if doc.doc_type == "Purchase Order" else "INVOICED_QUANTITY"
    if not rows:
        errors.append("Verify and enter line items before indexing.")
    for position, (row, ids) in enumerate(zip(rows, sources, strict=True), 1):
        if row.get("RECEIVED_QUANTITY") is not None or type(row.get("page")) is not int or row["page"] not in doc.pages:
            raise ValueError("Use an assigned source page and no inferred receipt quantities.")
        key: str = row.get("id") or str(uuid4())
        parents = [existing[p] for p in ids]
        old = existing.get(key)
        page = row["page"]
        cells = {field: clean(row.get(field)) for field in ROW_FIELDS}
        currency = (cells["CURRENCY"] or table["currency"] or extraction.DEFAULT_CURRENCY).upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError(f"Row {position}: use a three-letter currency code.")
        cells["CURRENCY"] = currency
        numbers = {field: number(cells[field]) for field in NUMERIC}
        if any(cells[k] and numbers[k] is None for k in NUMERIC):
            raise ValueError(f"Row {position}: invalid decimal.")
        percent, discount = numbers["DISCOUNT_PERCENT"], numbers["DISCOUNT_AMOUNT"]
        if percent is not None and not 0 <= percent <= PERCENT:
            errors.append(f"Row {position}: discount percent must be between 0 and 100.")
        if cells["LINE_NUMBER"]:
            if cells["LINE_NUMBER"] in printed:
                errors.append(f"Row {position}: duplicate or conflicting printed line number.")
            printed.add(cells["LINE_NUMBER"])
        if not any(cells[k] for k in ("DESCRIPTION", "INTERNAL_PRODUCT_NUMBER", "VENDOR_ITEM_NUMBER")):
            errors.append(f"Row {position}: missing product or description.")
        ordered, price, amount = numbers[quantity], numbers["UNIT_PRICE"], numbers["LINE_AMOUNT"]
        if ordered is None or price is None or amount is None:
            errors.append(f"Row {position}: check quantity, price and amount.")
        else:
            with localcontext() as context:
                context.prec = 80
                gross = ordered * price
                net = gross * (1 - (percent or 0) / PERCENT)
                if net - (discount or 0) != amount:
                    errors.append(f"Row {position}: verify amount, discounts and rounding.")
        fields, overrides, slots = _provenance(doc, row, key, cells, parents, run_id, position, evidence)
        for p, values in slots.items():
            coverage[str(p)].update(values)
        ancestry = ids if "parents" in row else old.parents if old else []
        lines.append(
            Line(
                pk=key,
                document=doc,
                position=position,
                page=page,
                cells=cells,
                pages=[p for p in doc.pages if p in slots],
                parents=ancestry,
                run_id=run_id or (parents[0].run_id if parents else None),
                evidence={"fields": fields, "slots": slots},
                overrides=overrides,
                reviewed=reviewed,
                search_text=" ".join(v for v in cells.values() if v),
                **{k.lower(): v for k, v in numbers.items()},
            )
        )
    for page, minimum in table["minimum"].items():
        if len(coverage[page]) < minimum:
            missing.append(f"Page {page}: incomplete line item coverage.")
    errors.extend(_validate_totals(doc, lines, table))
    return lines, errors, missing


def eligibility(doc: Document, rows: list[Any]) -> JSONObject:
    check = Document(pk=doc.pk, source=doc.source, pages=doc.pages, doc_type=doc.doc_type)
    blockers: list[str] = []
    if not doc.active or "ambiguous_boundary" in doc.issues:
        blockers.append("Confirm the current grouping.")
    if doc.candidate:
        blockers.append("Compare the pending proposal.")
    try:
        blockers.extend(prepare_headers(check, doc.headers))
        _, errors, missing = prepare_lines(check, rows)
        blockers.extend(errors + missing)
    except ValueError as error:
        blockers.append(str(error))
    return {
        "blockers": blockers,
        "can_approve": not blockers,
        "requires_note": bool(doc.issues),
        "eligible": not blockers
        and not doc.issues
        and doc.state == "Indexed"
        and not doc.lines.filter(reviewed=False).exists(),
    }


def match_rows(proposal: JSONObject, matches: object, deleted: object, saved: Iterable[str]) -> None:
    if not isinstance(matches, list) or len(matches) != len(proposal["rows"]):
        raise ValueError("Match every proposed row or explicitly mark it new.")
    matched: set[str] = set()
    for row, match in zip(proposal["rows"], matches, strict=True):
        if isinstance(match, list):
            if not match or not all(isinstance(p, str) for p in match):
                raise ValueError("Choose saved parent rows or mark the result new.")
            row["parents"] = match
            row["id"] = match[0] if match[0] not in matched else None
            matched.update(match)
        elif isinstance(match, str) or match is None:
            row["id"] = match
            if match is not None:
                matched.add(match)
        else:
            raise ValueError("Invalid row correspondence.")
    if (
        not isinstance(deleted, list)
        or not all(isinstance(p, str) for p in deleted)
        or len(set(deleted)) != len(deleted)
        or set(deleted) != set(saved) - matched
    ):
        raise ValueError("Explicitly confirm each unmatched saved row for deletion.")


def row_changes(before: list[JSONObject], submitted: list[JSONObject], after: list[JSONObject]) -> list[JSONObject]:
    """Record direct edges, not a guess based on cell equality or printed numbers."""
    edges: defaultdict[str, list[str]] = defaultdict(list)
    changes: list[JSONObject] = []
    for row, result in zip(submitted, after, strict=False):
        ids = row.get("parents", [row["id"]] if row.get("id") else [])
        for parent in ids:
            edges[parent].append(result["id"])
        if len(ids) > 1 or not ids:
            changes.append({"action": "merge" if ids else "add", "from": ids, "to": [result["id"]]})
    for prior in before:
        key = prior["id"]
        if len(edges[key]) != 1:
            changes.append({"action": "split" if edges[key] else "delete", "from": [key], "to": edges[key]})
    return changes


@transaction.atomic
def apply_values(doc: Document, result: JSONObject, approve: bool = False, note: str = "") -> None:
    if not doc.active:
        raise StaleProposalError("Document grouping is no longer active.")
    if "ambiguous_boundary" in doc.issues:
        raise ValueError("Confirm or correct page grouping before editing this document.")
    previous = doc.headers
    doc.doc_type = result["doc_type"]
    proposed = "run_id" in result
    errors = prepare_headers(doc, result["raw_headers"] if proposed else result["headers"])
    if proposed and doc.headers != result["headers"]:
        raise StaleProposalError("Vendor mapping changed. Discard the proposal and rerun extraction.")
    lines, row_errors, missing = prepare_lines(
        doc, result["rows"], run_id=result.get("run_id"), evidence=result.get("row_evidence"), reviewed=approve
    )
    if proposed and doc.candidate and missing:
        raise ValueError("Incomplete proposal. Keep the current rows and rerun extraction.")
    errors.extend(row_errors + missing)
    warnings: list[str] = result["source_issues"] if "source_issues" in result else result["issues"]
    if approve and errors:
        raise ValueError(" ".join(errors))
    if approve and (warnings or doc.issues) and not note:
        raise ValueError("Explain how the review issues were resolved.")
    doc.evidence = {
        key: page
        for key, page in result["evidence"].items()
        if key == "DOC_TYPE" or (doc.headers.get(key) and (proposed or previous.get(key) == doc.headers[key]))
    }
    doc.extraction_issues = result.get("source_issues", result["issues"])
    doc.issues = [] if approve else list(dict.fromkeys(errors + warnings))
    doc.state = "Indexed" if approve else "Needs review"
    mapped = doc.paperless_id or doc.source.owner.username in settings.LAB_MAPPING.get("operators", {})
    publish = not settings.LAB_STANDALONE and settings.LAB_REPOSITORY_URL and mapped
    doc.sync_state = ("Pending" if approve else "Not published") if publish else "Local only"
    doc.save()
    existing = {} if proposed else {link.key: link for link in doc.links.all()}
    links: list[POReference] = []
    for key in doc.headers["PO_NUMBER"]:
        old = existing.get(key)
        links.append(
            POReference(
                document=doc,
                key=key,
                reviewed=approve,
                page=old.page if old else doc.evidence.get("PO_NUMBER"),
                origin=old.origin if old else result.get("origin", "reviewer"),
            )
        )
    doc.links.all().delete()
    POReference.objects.bulk_create(links)
    doc.lines.all().delete()
    Line.objects.bulk_create(lines)
    if doc.sync_state == "Pending":
        Projection.objects.create(document=doc, revision=doc.revision)


def grouping_hash(doc: Document) -> str:
    identity = [doc.source.sha256, doc.grouping_revision, doc.pages]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def store_run(doc: Document, result: object, version: str = VERSION, origin: str = "extractor") -> JSONObject:
    required = {"doc_type", "headers", "rows", "issues", "evidence", "pages"}
    if (
        not isinstance(result, dict)
        or not required <= result.keys()
        or result.keys() - required - {"observations", "row_evidence"}
    ):
        raise ValueError("Invalid extraction response.")
    kind = result["doc_type"]
    if (
        not isinstance(kind, str)
        or not isinstance(result["issues"], list)
        or not all(isinstance(issue, str) for issue in result["issues"])
    ):
        raise ValueError("Invalid extraction response.")
    if (
        result["pages"] != doc.pages
        or not doc.pages
        or not isinstance(result["evidence"], dict)
        or any(type(page) is not int for page in result["pages"])
        or any(type(page) is not int or page not in doc.pages for page in result["evidence"].values())
    ):
        raise ValueError("Invalid or incomplete page coverage.")
    check = Document(pk=doc.pk, doc_type=kind, pages=doc.pages, source=doc.source)
    errors = prepare_headers(check, result["headers"])
    record = Run(document=doc, version=version)
    lines, row_errors, missing = prepare_lines(
        check, result["rows"], run_id=str(record.pk), evidence=result.get("row_evidence")
    )
    if any({"id", "parents", "pages"} & row.keys() for row in result["rows"]):
        raise ValueError("Extraction cannot assign row identifiers or override evidence pages.")
    fields = {"DOC_TYPE": kind, **check.headers}
    if set(result["evidence"]) - set(fields):
        raise ValueError("Unexpected header evidence.")
    evidence = {k: page for k, page in result["evidence"].items() if fields[k]}
    issues = list(result["issues"])
    if not check.vendor and any(
        _receiver(item["raw"])
        for label in ("BILL TO", "SHIP TO", "VENDOR_NAME")
        for item in result.get("observations", {}).get(label, [])
    ):
        issues.append("self_organization_not_vendor")
    for key, value in fields.items():
        if value and key not in evidence:
            issues.append(f"unverified_{key.lower()}")
    record.result = {
        **result,
        "headers": check.headers,
        "raw_headers": result["headers"],
        "evidence": evidence,
        "issues": list(dict.fromkeys(errors + row_errors + missing + issues)),
        "row_confidence": [dict.fromkeys(ROW_FIELDS) for line in lines],
        "table": extraction.table_context(doc.source.analysis, doc.pages) if kind in ROW_TYPES else None,
        "source_issues": issues,
        "confidence": dict.fromkeys(fields),
        "run_id": str(record.pk),
        "revision": doc.revision,
        "grouping_hash": grouping_hash(doc),
        "version": version,
        "origin": origin,
    }
    record.save()
    stored: JSONObject = deepcopy(record.result)
    return stored


def checked_proposal(doc: Document) -> JSONObject:
    candidate: JSONObject | None = doc.candidate
    run_id = candidate.get("run_id") if candidate else None
    if (
        candidate is None
        or run_id is None
        or candidate.get("revision") != doc.revision
        or candidate.get("grouping_hash") != grouping_hash(doc)
        or not doc.runs.filter(pk=run_id, result=candidate).exists()
    ):
        raise StaleProposalError("Stale proposal. Discard it and rerun extraction.")
    return deepcopy(candidate)


def run(doc: Document, kind: str | None = None) -> JSONObject | None:
    if "ambiguous_boundary" in doc.issues:
        raise ValueError("Confirm or correct page grouping before extracting this document.")
    if settings.LAB_STANDALONE:
        ModelJob.objects.get_or_create(
            document=doc,
            grouping=grouping_hash(doc),
            revision=doc.revision,
            prompt=MODEL_VERSION,
            defaults={"kind": kind or ""},
        )
        return None
    result = extraction.extract(doc.source.analysis, doc.pages, kind)
    if "ambiguous_boundary" in result["issues"]:
        # Only explicitly confirmed groups reach extraction with this page evidence.
        result["issues"].remove("ambiguous_boundary")
    return store_run(doc, result)


def _extract_group(doc: Document, position: int, extracted: list[Document]) -> None:
    doc.issues = []
    doc.group_position = position
    result = run(doc)
    if result is None:
        doc.save(update_fields=["issues", "group_position"])
    else:
        apply_values(doc, result)
        extracted.append(doc)


@transaction.atomic
def group(source: Source, groups: object, actor: str, note: str = "") -> list[Document]:
    if (
        not isinstance(groups, list)
        or not groups
        or any(not isinstance(g, list) or not g or any(type(p) is not int for p in g) for g in groups)
        or sorted(p for g in groups for p in g) != list(range(1, len(source.analysis) + 1))
    ):
        raise ValueError("Assign every page exactly once.")
    old = list(source.documents.select_for_update().filter(active=True).order_by("group_position"))
    if old and not note.strip():
        raise ValueError("Explain the page changes.")
    keep = {tuple(d.pages): d for d in old}
    changed = [d for d in old if d.pages not in groups]
    projections = Projection.objects.select_for_update().filter(document__in=changed)
    if any(d.paperless_id for d in changed) or any(
        job.task_id or job.attempts or job.state not in ("Pending", "Stale") for job in projections
    ):
        raise ValueError("Reconcile published repository documents before regrouping.")
    projections.filter(state="Pending").update(state="Stale")
    source.revision += 1
    source.state = "Processed"
    source.lease = None
    source.error = ""
    source.save(update_fields=["revision", "state", "analysis", "lease", "error"])
    Document.objects.filter(pk__in=[d.pk for d in changed]).update(active=False)
    current: list[Document] = []
    pending: list[list[int]] = []
    extracted: list[Document] = []
    for position, pages in enumerate(groups):
        doc: Document | None = keep.get(tuple(pages))
        if not doc:
            doc = Document.objects.create(
                source=source, pages=pages, grouping_revision=source.revision, group_position=position
            )
        if not old and any("ambiguous_boundary" in source.analysis[n - 1]["issues"] for n in pages):
            doc.issues = ["ambiguous_boundary", "Confirm or correct page grouping before extraction."]
            doc.save(update_fields=["issues"])
            pending.append(pages)
        elif tuple(pages) not in keep or "ambiguous_boundary" in doc.issues:
            _extract_group(doc, position, extracted)
        elif doc.group_position != position:
            doc.group_position = position
            doc.save(update_fields=["group_position"])
        current.append(doc)
    # Snapshot after the loop so every extracted document's rows load in one query.
    prefetch_related_objects(extracted, "lines", "links")
    for doc in extracted:
        Event.objects.create(source=source, document=doc, actor="worker", action="Extracted", after=snapshot(doc))
    Event.objects.create(
        source=source,
        actor=actor,
        action="Grouped",
        before=[d.pages for d in old],
        after={"groups": groups, "note": note, "pending_confirmation": pending},
    )
    return current


def _fail(source: Source, message: str) -> None:
    source.state, source.error, source.lease = "Failed", message, None
    source.save(update_fields=["state", "error", "lease"])
    Event.objects.create(
        source=source, actor="worker", action="Failed", after={"attempt": source.attempts, "error": message}
    )


def _leased(job: Source) -> Source | None:
    return (
        Source.objects.select_for_update()
        .filter(
            pk=job.pk,
            state="Processing",
            attempts=job.attempts,
            lease=job.lease,
            revision=job.revision,
            lease__gt=timezone.now(),
        )
        .first()
    )


def _permitted(source: Source) -> bool:
    return source.owner.is_active and source.owner.has_perms(("documents.view_document", "documents.change_document"))


def _report(job: Source, stage: str, done: int, total: int) -> None:
    # Renew long-running scans only while this worker still owns the lease.
    owned = Source.objects.filter(pk=job.pk, state="Processing", lease=job.lease)
    progress = {"stage": stage, "done": done, "total": total}
    if settings.LAB_STANDALONE:
        now = timezone.now()
        renewed = now + LEASE
        if owned.filter(lease__gt=now).update(progress=progress, lease=renewed):
            job.lease = renewed
    else:
        owned.update(progress=progress)


def process_one(owner: User | None = None) -> bool:  # noqa: C901 -- pre-existing; see GUARDRAILS_TODO.md
    now = timezone.now()
    with transaction.atomic():
        queue = Source.objects.select_for_update(skip_locked=True)
        if owner is not None:
            queue = queue.filter(owner=owner)
        job = (
            queue.filter(
                Q(state="Received") | Q(state="Processing", lease__lte=now) | Q(state="Processing", lease=None)
            )
            .order_by("created_at")
            .first()
        )
        if not job:
            return False
        if job.attempts >= MAX_ATTEMPTS:
            _fail(job, "Processing lease expired repeatedly.")
            return True
        if not _permitted(job):
            _fail(job, "Upload permission no longer available.")
            return True
        job.state = "Processing"
        job.attempts += 1
        job.lease = now + LEASE
        job.progress = {"stage": "Starting", "done": 0, "total": 0}
        job.save(update_fields=["state", "attempts", "lease", "progress"])
    analysis = None
    try:
        analysis = job.analysis or extraction.analyze(
            source_bytes(job), on_page=lambda done, total: _report(job, "Reading pages", done, total)
        )
        # Preserve completed page analysis independently of proposal annotations.
        pages = deepcopy(analysis)
        groups = extraction.propose(pages)
        _report(job, "Extracting documents", 0, len(groups))
        with transaction.atomic():
            source = _leased(job)
            if not source:
                return True
            if not _permitted(source):
                _fail(source, "Upload permission no longer available.")
                return True
            source.analysis = pages
            group(source, groups, "worker")
            if job.lease <= timezone.now():
                transaction.set_rollback(True)
    except Exception as error:  # noqa: BLE001 -- worker boundary: any failure must mark the source Failed
        stage = "Page analysis" if analysis is None else "Grouping and extraction"
        message = str(error) if isinstance(error, extraction.InvalidPDFError) else f"{stage} failed. Retry processing."
        with transaction.atomic():
            source = _leased(job)
            if source:
                if analysis and not source.analysis:
                    source.analysis = analysis
                    source.save(update_fields=["analysis"])
                _fail(source, message)
    return True
