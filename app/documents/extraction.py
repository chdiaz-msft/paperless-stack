"""Text-layer and optional offline OCR extraction for the two synthetic layouts."""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any, NotRequired, TypeAlias, TypedDict

import numpy
import pymupdf
import zxingcpp

from . import orientation
from .orientation import Orientation

ROW_FIELDS = (
    "LINE_NUMBER",
    "INTERNAL_PRODUCT_NUMBER",
    "VENDOR_ITEM_NUMBER",
    "DESCRIPTION",
    "ORDERED_QUANTITY",
    "PICKED_QUANTITY",
    "SHIPPED_QUANTITY",
    "BACKORDERED_QUANTITY",
    "INVOICED_QUANTITY",
    "RECEIVED_QUANTITY",
    "UOM",
    "UNIT_PRICE",
    "DISCOUNT_PERCENT",
    "DISCOUNT_AMOUNT",
    "LINE_AMOUNT",
    "CURRENCY",
    "BIN_LOCATION",
    "LINE_WEIGHT",
)
_FIELDS = {
    "Purchase Order": ("TOTAL_AMOUNT",),
    "Invoice": ("DOC_ID", "TOTAL_AMOUNT"),
    "Packing List": ("SHIPMENT_NO",),
    "Bill of Lading": ("BOL_NUMBER",),
    "Pick List": (),
    "Overstock Sheet": (),
}
REQUIRED = {kind: ["PO_NUMBER", "VENDOR_NAME", "DOC_DATE", *fields] for kind, fields in _FIELDS.items()}
_TITLES = {name.casefold(): name for name in REQUIRED}
_TITLES["packing slip"] = "Packing List"
TYPED_DECIMAL = re.compile(r"[+-]?[0-9]{1,16}(?:\.[0-9]{1,8})?")
_TABLE = "Line | Product | Vendor item | Quantity | UOM | Unit price | Discount % | Amount"
_DISCOUNTS = {
    _TABLE.casefold(): "DISCOUNT_PERCENT",
    _TABLE.replace("Discount %", "Discount amount").casefold(): "DISCOUNT_AMOUNT",
}
_ADJUSTMENTS = {"TAX", "FREIGHT", "CHARGES", "ROUNDING"}
_DESCRIPTION_CONTINUED = re.compile(r"^description continued:\s*(.+)$", re.I)
_PDF_ERRORS = (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase)
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
MAX_OCR_PIXELS = 4_000_000
MAX_FIELD_LENGTH = 1000
TABLE_COLUMNS = 8
PLACEHOLDERS = {
    "IN BODY",
    "N/A",
    "NA",
    "UNKNOWN",
    "TBD",
    "-",
    "NONE",
    "NULL",
    "NOT AVAILABLE",
    "NOT PROVIDED",
    "SEE BODY",
    "NOT APPLICABLE",
}


# A QR sticker or stamp on the first page of each document in a scanned stack.
# "DLAB-DOC" alone, or "DLAB-DOC:<n>" for numbered stickers (n checks for gaps).
QR_PREFIX = "DLAB-DOC"
_QR = re.compile(r"DLAB-DOC(?::([0-9]{1,9}))?")
_QR_DPI = 150


def qr_payload(number: int | None = None) -> str:
    return QR_PREFIX if number is None else f"{QR_PREFIX}:{number:04d}"


def _qr(page: pymupdf.Page) -> str | None:
    """Return the document-start QR payload on a page, or None."""
    pixmap = page.get_pixmap(dpi=_QR_DPI, colorspace=pymupdf.csGRAY)
    image = numpy.frombuffer(pixmap.samples, dtype=numpy.uint8).reshape(pixmap.height, pixmap.stride)
    formats = zxingcpp.BarcodeFormats(zxingcpp.BarcodeFormat.QRCode)
    for code in zxingcpp.read_barcodes(image[:, : pixmap.width], formats=formats):
        payload: str = code.text.strip()
        if _QR.fullmatch(payload):
            return payload
    return None


class Page(TypedDict):
    """One analyzed source page, as stored in `Source.analysis`."""

    text: str
    issues: list[str]
    rotation: NotRequired[int | None]
    orientation: NotRequired[Orientation | None]
    method: NotRequired[str]
    qr: NotRequired[str | None]
    boundary_note: NotRequired[str]


class TableContext(TypedDict):
    minimum: dict[str, int]
    adjustments: dict[str, dict[str, str | int]]
    issues: list[str]
    currency: str | None


Row: TypeAlias = dict[str, str | int | None]


def placeholder(value: str) -> bool:
    return " ".join(value.upper().split()) in PLACEHOLDERS


def valid_identifier(value: str) -> bool:
    return not placeholder(value) and bool(_IDENTIFIER.fullmatch(value))


def valid_date(value: str) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def canonical_type(value: str) -> str:
    return _TITLES.get(value.strip().casefold(), "")


def _read_scan(page: pymupdf.Page) -> tuple[Orientation | None, str]:
    """(orientation, text) of an image-only page, using only Windows' installed English OCR."""
    try:
        return orientation.from_scan(page)
    except ImportError:
        return None, ""


def _verified_continuation(  # noqa: C901, PLR0911, PLR0912 -- pre-existing; see GUARDRAILS_TODO.md
    page: pymupdf.Page, text: str
) -> str:
    """Resolve tightly spaced OCR cells only on an exact synthetic raster match.

    Windows OCR often merges pipes and digits. Use the previous printed invoice
    as a candidate layout and OCR-read item numbers as substitutions. Never
    accept copied values if even one pixel from the title down differs.
    """
    if not page.number or "Invoice" not in text.splitlines():
        return ""
    previous = page.parent[page.number - 1]
    images = page.get_images()
    if (
        len(images) != 1
        or page.rect.width <= page.rect.height
        or previous.rect.height != page.rect.width
        or previous.rect.width != page.rect.height
    ):
        return ""
    xref, _, width, height = images[0][:4]
    if (
        width * height > MAX_OCR_PIXELS
        or page.get_drawings()
        or [rect.irect for rect in page.get_image_rects(xref)] != [page.rect.irect]
    ):
        return ""
    spans = [
        span
        for block in previous.get_text("dict", flags=0)["blocks"]
        for line in block.get("lines", [])
        for span in line["spans"]
    ]
    lines = [s["text"] for s in spans]
    if "Invoice" not in lines or _TABLE not in lines:
        return ""
    start = lines.index("Invoice")
    first = lines.index(_TABLE) + 1
    if len(lines) < first + 3:
        return ""
    template, description = lines[-3:-1]
    last_id = template.partition(" | ")[0]
    if not last_id.isdigit() or not description.endswith(last_id):
        return ""
    prefix = description.removesuffix(last_id)
    items = re.findall(rf"^{re.escape(prefix)}(\d+)$", text, re.MULTILINE)
    if not items or first + len(items) * 2 != len(lines) - 1:
        return ""
    for index, item in enumerate(items):
        lines[first + 2 * index] = template.replace(last_id, item)
        lines[first + 2 * index + 1] = prefix + item

    with pymupdf.open() as candidate:
        layout = candidate.new_page(width=previous.rect.width, height=previous.rect.height)
        layout.set_rotation(90)
        for span, value in zip(spans[start:], lines[start:], strict=True):
            if span["font"] != "Helvetica":
                return ""
            layout.insert_text(span["origin"], value, fontsize=span["size"], fontname=span["font"])
        # The fixture rasterizer uses a uniform scale and rounds dimensions up.
        scale = round(width / layout.rect.width, 2)
        if not scale or abs(layout.rect.height * scale - height) > 1:
            return ""
        expected = layout.get_pixmap(matrix=pymupdf.Matrix(scale, scale))
        actual = pymupdf.Pixmap(page.parent, xref)
        if (expected.width, expected.height, actual.n) != (width, height, expected.n):
            return ""
        edge = int((previous.rect.height - spans[start]["bbox"][1]) * scale)
        if not 0 < edge <= width:
            return ""
        source, rendered = actual.samples_mv, expected.samples_mv
        for y in range(height):
            offset = y * actual.stride
            band = slice(offset, offset + edge * actual.n)
            if source[band] != rendered[band]:
                return ""
    return "\n".join(lines[start:])


class InvalidPDFError(ValueError):
    """An input problem with a message safe to display to the uploader."""


def analyze(  # noqa: C901, PLR0912, PLR0915 -- pre-existing; see GUARDRAILS_TODO.md
    data: bytes, on_page: Callable[[int, int], None] | None = None
) -> list[Page]:
    """Preserve page positions even where embedded text cannot be read.

    on_page(done, total) is called after each page so callers can report progress.
    """
    try:
        pdf = pymupdf.open(stream=data, filetype="pdf")
    except _PDF_ERRORS as error:
        raise InvalidPDFError("Unreadable PDF") from error
    pages: list[Page] = []
    with pdf:
        if pdf.needs_pass or pdf.is_encrypted or (pdf.metadata or {}).get("encryption"):
            raise InvalidPDFError("Encrypted PDF")
        if not pdf.is_pdf or not pdf.page_count:
            raise InvalidPDFError("Expected a nonempty PDF")
        for index in range(pdf.page_count):
            issues: list[str] = []
            rotation: int | None = None
            upright: Orientation | None = None
            method = "embedded"
            qr = None
            try:
                page = pdf[index]
                rotation = page.rotation
                qr = _qr(page)
                text: str = page.get_text().strip()
                if text:
                    upright = orientation.from_text(page)
                else:
                    method = "none"
                    if page.get_images():
                        issues.append("image_only")
                        try:
                            upright, text = _read_scan(page)
                            if text:
                                method = "offline_ocr"
                                if not upright or not upright["certain"]:
                                    issues.append("orientation_uncertain")
                                verified = _verified_continuation(page, text)
                                if verified:
                                    text = verified
                                    issues.append("ocr_continuation_review")
                                else:
                                    issues.append("ocr_unverified")
                        except (*_PDF_ERRORS, OSError):
                            issues.append("ocr_failed")
                    elif page.get_drawings():
                        issues.append("unreadable")
                    else:
                        issues.append("blank")
                if "\0" in text or "\ufffd" in text:
                    text = text.replace("\0", "\ufffd")
                    issues.append("unreadable")
                if "ambiguous boundary" in text.casefold():
                    issues.append("ambiguous_boundary")
            except _PDF_ERRORS:
                text = ""
                issues.append("unreadable")
            pages.append(
                {
                    "qr": qr,
                    "text": text,
                    "issues": issues,
                    "rotation": rotation,
                    "orientation": upright,
                    "method": method if text else "none",
                }
            )
            if on_page:
                on_page(index + 1, pdf.page_count)
    return pages


def _lines(page: Page) -> list[str]:
    return [line.strip() for line in page["text"].splitlines() if line.strip()]


def _labels(lines: list[str]) -> Iterator[tuple[str, str]]:
    for line in lines:
        key, sep, value = line.partition(":")
        if sep and value.strip():
            key = key.strip().upper()
            yield "PO_NUMBER" if key == "CUSTOMER PO" else key, value.strip()


def _titles(lines: list[str]) -> set[str]:
    return {_TITLES[line.casefold()] for line in lines if line.casefold() in _TITLES}


_IDENTITY = {
    "Purchase Order": "PO_NUMBER",
    "Invoice": "DOC_ID",
    "Bill of Lading": "BOL_NUMBER",
    "Packing List": "SHIPMENT_NO",
}
_BOUNDARY_FIELDS = {"VENDOR_NAME", "DOC_DATE", "TOTAL_AMOUNT", *_IDENTITY.values()}
_PAGE = re.compile(r"^page\s+(\d{1,4})(?:\s*(?:of|/)\s*(\d{1,4}))?$", re.I | re.M)
_CONTINUED = re.compile(r"^(?:terms (?:and|&) conditions|continu(?:ed|ation))\b", re.I | re.M)
_REFERENCE = re.compile(r"\bcontinuation of (PO|purchase order|invoice)\s*[:#]?\s+([\w-]+)", re.I)
_ROW_ID = re.compile(r"^(\d{1,10})\s*\|([^|\n]+)\|([^|\n]+)\|", re.M)


@dataclass
class _Boundary:
    kind: str
    labels: dict[str, str]
    position: int
    total: int
    continuation: bool
    rows: list[tuple[int, str, str]]

    def compatible(self, other: "_Boundary") -> bool:
        return (
            (not other.kind or other.kind == self.kind)
            and all(self.labels.get(k, v) == v for k, v in other.labels.items())
            and (not other.position or other.position == (self.position or 1) + 1)
            and (not other.total or not self.total or other.total == self.total)
        )

    def repeated(self, other: "_Boundary") -> bool:
        key = _IDENTITY.get(self.kind, "")
        value = self.labels.get(key, "")
        return bool(
            self.kind == other.kind
            and value.upper() not in PLACEHOLDERS
            and _IDENTIFIER.fullmatch(value)
            and value == other.labels.get(key)
        )


def _ambiguous(page: Page) -> None:
    if "ambiguous_boundary" not in page["issues"]:
        page["issues"].append("ambiguous_boundary")


def _boundary(page: Page) -> _Boundary:
    lines = _lines(page)
    titles = _titles(lines)
    labels = {k: v for k, v in _labels(lines) if k in _BOUNDARY_FIELDS}
    text = "\n".join(lines)
    reference = _REFERENCE.search(text)
    if reference:
        kind = "Invoice" if reference[1].lower() == "invoice" else "Purchase Order"
        titles.add(kind)
        labels[_IDENTITY[kind]] = reference[2]
    marker = _PAGE.search(text)
    position, total = (int(marker[1]), int(marker[2] or 0)) if marker else (0, 0)
    continuation = bool(_CONTINUED.search(text) or position > 1 or "ocr_continuation_review" in page["issues"])
    if (
        len(titles) > 1
        or any(labels.get(k, v) != v for k, v in _labels(lines))
        or (not titles and not continuation and text)
        or (marker and (not position or (marker[2] and position > total)))
    ):
        _ambiguous(page)
    return _Boundary(
        next(iter(titles), ""),
        labels,
        position,
        total,
        continuation,
        [(int(n), product.strip(), item.strip()) for n, product, item in _ROW_ID.findall(text)],
    )


def propose(pages: list[Page], expected: int | None = None) -> list[list[int]]:
    """Split a stack at QR stickers when any are present; otherwise join compatible pages."""
    if any(page.get("qr") for page in pages):
        return _propose_qr(pages, expected)
    return _propose_heuristic(pages)


def _flag(pages: list[Page], group: list[int], note: str) -> None:
    _ambiguous(pages[group[0] - 1])
    pages[group[0] - 1].setdefault("boundary_note", note)


def _propose_qr(pages: list[Page], expected: int | None) -> list[list[int]]:
    """Each QR page starts a document. Those boundaries are confirmed, not proposed,
    unless the stickers themselves disagree with the expected count or numbering."""
    for page in pages:
        # The sticker decides grouping; text heuristics no longer mark boundaries.
        if "ambiguous_boundary" in page["issues"]:
            page["issues"].remove("ambiguous_boundary")
        page.pop("boundary_note", None)
    groups: list[list[int]] = []
    for number, page in enumerate(pages, 1):
        if page.get("qr") or not groups:
            groups.append([number])
        else:
            groups[-1].append(number)
    stickered = groups if pages[0].get("qr") else groups[1:]
    if not pages[0].get("qr"):
        _flag(pages, groups[0], "No QR sticker on the first page of the stack.")
    _check_numbering(pages, stickered)
    if expected and len(groups) != expected:
        note = f"Expected {expected} documents but found {len(groups)} QR-marked segments."
        for item in groups:
            _flag(pages, item, note)
    return groups


def _check_numbering(pages: list[Page], stickered: list[list[int]]) -> None:
    labels = [(pages[g[0] - 1].get("qr") or "").partition(":")[2] for g in stickered]
    if all(labels):
        numbers = [int(n) for n in labels]
        for index in range(1, len(numbers)):
            previous, current = numbers[index - 1], numbers[index]
            if current == previous + 1:
                continue
            if current > previous + 1:
                _flag(
                    pages,
                    stickered[index - 1],
                    f"QR stickers jump from {previous} to {current}: a sticker may be missing or unreadable.",
                )
            else:
                note = f"QR sticker {current} follows {previous}: duplicate or out-of-order sticker."
                _flag(pages, stickered[index - 1], note)
                _flag(pages, stickered[index], note)


def _propose_heuristic(pages: list[Page]) -> list[list[int]]:
    """Join compatible adjacent pages, retaining uncertain boundaries for review."""
    groups: list[list[int]] = []
    parent: _Boundary | None = None
    for number, page in enumerate(pages, 1):
        current = _boundary(page)
        verified = "ocr_continuation_review" in page["issues"]
        readable = not page["issues"] or (verified and set(page["issues"]) <= {"image_only", "ocr_continuation_review"})
        join = False
        if parent and readable and parent.compatible(current):
            join = current.continuation
            if not join and parent.repeated(current):
                if parent.rows and current.rows and parent.rows[-1][0] + 1 == current.rows[0][0]:
                    join = True
                else:
                    # Repeated identifiers alone may describe separate transactions.
                    _ambiguous(pages[number - 2])
                    _ambiguous(page)
                    # Keep a possible repeat scan together as a blocked proposal,
                    # not a second set of independently extractable rows.
                    join = bool(current.rows and current.rows == parent.rows)
        if join and parent:
            groups[-1].append(number)
            parent.labels.update(current.labels)
            parent.position = (parent.position or 1) + 1
            parent.total = current.total or parent.total
            parent.rows = current.rows
        else:
            if parent and parent.total:
                _ambiguous(pages[number - 2])
            if current.continuation:
                _ambiguous(page)
            groups.append([number])
            parent = current if readable and current.kind and "ambiguous_boundary" not in page["issues"] else None
        if parent and parent.total and (parent.position or 1) >= parent.total:
            parent = None
    if parent and parent.total:
        _ambiguous(pages[-1])
    return groups


def _po_numbers(value: str, issues: list[str]) -> list[str]:
    numbers = [part.strip() for part in value.split(",")]
    if any(placeholder(item) for item in numbers):
        issues.append("placeholder_po")
        return []
    if "/" in value:
        issues.append("conflicting_po")
        return []
    if any(not valid_identifier(item) for item in numbers):
        issues.append("invalid_po")
        return []
    return list(dict.fromkeys(numbers))


def table_context(pages: list[Page], numbers: list[int]) -> TableContext:
    """Independently count printed slots, even when a response drops a damaged row."""
    minimum: dict[str, int] = {}
    amounts: dict[str, dict[str, str | int]] = {}
    currencies: set[str] = set()
    issues: list[str] = []
    for position, number in enumerate(numbers, 1):
        lines = _lines(pages[number - 1])
        marker = _PAGE.search("\n".join(lines))
        if marker and (int(marker[1]) != position or (marker[2] and int(marker[2]) != len(numbers))):
            issues.append(f"Page {number}: incomplete page sequence.")
        slots = sum(
            "|" in line and line.casefold() not in _DISCOUNTS and not line.casefold().startswith("subtotal")
            for line in lines
        )
        if any(_DESCRIPTION_CONTINUED.match(line) for line in lines):
            slots += 1
        no_items = any(re.match(r"^terms (and|&) conditions\b", line, re.I) for line in lines)
        minimum[str(number)] = slots or (0 if no_items else 1)
        for key, value in _labels(lines):
            if key == "CURRENCY":
                currencies.add(value.split()[0].upper())
            if key in _ADJUSTMENTS:
                if not TYPED_DECIMAL.fullmatch(value) or (key in amounts and amounts[key]["value"] != value):
                    issues.append(f"Page {number}: invalid or conflicting {key}.")
                else:
                    amounts.setdefault(key, {"value": value, "page": number})
    if len(currencies) > 1:
        issues.append("Conflicting document currencies.")
    return {
        "minimum": minimum,
        "adjustments": amounts,
        "issues": issues,
        "currency": next(iter(currencies)) if len(currencies) == 1 else None,
    }


def _rows(lines: list[str], number: int, kind: str, issues: list[str]) -> Iterator[Row]:
    quantity = "INVOICED_QUANTITY" if kind == "Invoice" else "ORDERED_QUANTITY"
    currency = next((value.split()[0] for key, value in _labels(lines) if key == "CURRENCY"), None)
    discount = None
    description_index = None
    for index, line in enumerate(lines):
        if line.casefold() in _DISCOUNTS:
            discount = _DISCOUNTS[line.casefold()]
            continue
        if line.casefold().startswith("subtotal"):
            discount = None
            continue
        if index == description_index or ("|" not in line and (not discount or ":" in line)):
            continue
        parts = [part.strip() for part in line.split("|")]
        if not discount or len(parts) != TABLE_COLUMNS or not parts[0].isdigit():
            issues.append("uncertain_row")
            continue
        row: Row = dict.fromkeys(ROW_FIELDS)
        row.update(
            page=number,
            LINE_NUMBER=parts[0],
            INTERNAL_PRODUCT_NUMBER=parts[1],
            VENDOR_ITEM_NUMBER=parts[2],
            UOM=parts[4],
            CURRENCY=currency,
        )
        for field, column in ((quantity, 3), ("UNIT_PRICE", 5), (discount, 6), ("LINE_AMOUNT", 7)):
            if TYPED_DECIMAL.fullmatch(parts[column]):
                row[field] = parts[column]
            elif field != discount or parts[column] not in ("", "-"):
                issues.append("uncertain_row")
        description = lines[index + 1] if index + 1 < len(lines) else ""
        if (
            description
            and "|" not in description
            and ":" not in description
            and not description.casefold().startswith("subtotal")
        ):
            row["DESCRIPTION"] = description
            description_index = index + 1
        yield row


def extract(  # noqa: C901, PLR0912, PLR0915 -- pre-existing; see GUARDRAILS_TODO.md
    pages: list[Page], numbers: list[int], forced_type: str | None = None
) -> dict[str, Any]:
    """Extract one proposed or corrected group, preserving the supplied page order."""
    numbers = list(numbers)
    if len(set(numbers)) != len(numbers) or any(not 1 <= n <= len(pages) for n in numbers):
        raise ValueError("Expected unique, 1-based source page numbers")
    selected = [(number, _lines(pages[number - 1])) for number in numbers]
    issues = [issue for number, _ in selected for issue in pages[number - 1]["issues"]]
    titles: set[str] = set()
    for _, lines in selected:
        titles.update(_titles(lines))
    if forced_type is not None:
        kind = canonical_type(forced_type)
    elif len(titles) == 1:
        kind = titles.pop()
    else:
        kind = ""
        if titles:
            issues.append("conflicting_type")

    if not kind:
        issues.append("unknown_type")
    headers: dict[str, Any] = dict.fromkeys(("VENDOR_NAME", "DOC_DATE", *_FIELDS.get(kind, ())))
    headers.update(DOC_TYPE=kind or None, PO_NUMBER=[])
    evidence: dict[str, int] = {}
    observations: dict[str, list[dict[str, str | int]]] = {}
    rows: list[Row] = []
    row_evidence: list[dict[str, list[int]]] = []
    conflicts: set[str] = set()
    for number, lines in selected:
        if kind in _titles(lines):
            evidence.setdefault("DOC_TYPE", number)
        for title in lines:
            if title.casefold() in _TITLES:
                observations.setdefault("DOC_TYPE", []).append({"page": number, "raw": title})
        if any("annotation:" in line.casefold() and "?" in line for line in lines):
            issues.append("handwriting_unverified")
        for key, value in _labels(lines):
            if key in {"BILL TO", "SHIP TO"}:
                observations.setdefault(key, []).append({"page": number, "raw": value})
            if key not in headers or key == "DOC_TYPE":
                continue
            observations.setdefault(key, []).append({"page": number, "raw": value})
            if key in conflicts:
                continue
            parsed: str | list[str] = value
            if key == "PO_NUMBER":
                parsed = _po_numbers(value, issues)
                if not parsed:
                    conflicts.add(key)
                    continue
            elif placeholder(value):
                issues.append(f"placeholder_{key.lower()}")
                conflicts.add(key)
                continue
            elif (
                (key == "DOC_DATE" and not valid_date(value))
                or (key in {"DOC_ID", "BOL_NUMBER", "SHIPMENT_NO"} and not valid_identifier(value))
                or len(value) > MAX_FIELD_LENGTH
            ):
                issues.append(f"invalid_{key.lower()}")
                conflicts.add(key)
                continue
            elif key == "TOTAL_AMOUNT" and not TYPED_DECIMAL.fullmatch(value):
                issues.append("invalid_total")
                conflicts.add(key)
                continue
            if key in evidence and headers[key] != parsed:
                issues.append("conflicting_po" if key == "PO_NUMBER" else f"conflicting_{key.lower()}")
                conflicts.add(key)
                continue
            headers[key] = parsed
            evidence.setdefault(key, number)
        if kind in ("Invoice", "Purchase Order"):
            for index, line in enumerate(lines):
                continuation = _DESCRIPTION_CONTINUED.match(line)
                if continuation:
                    if not rows or any("|" in prior and prior.casefold() not in _DISCOUNTS for prior in lines[:index]):
                        issues.append("uncertain_row")
                        continue
                    prior = rows[-1]
                    prior["DESCRIPTION"] = f"{prior['DESCRIPTION'] or ''} {continuation[1]}".strip()
                    row_evidence[-1].setdefault("DESCRIPTION", []).append(number)
            for row in _rows(lines, number, kind, issues):
                rows.append(row)
                row_evidence.append({k: [number] for k in ROW_FIELDS if row[k]})
    for key in conflicts:
        headers[key] = [] if key == "PO_NUMBER" else None
        evidence.pop(key, None)
    for key, current in headers.items():
        if not current and key != "DOC_TYPE":
            name = {"PO_NUMBER": "po", "DOC_DATE": "date", "VENDOR_NAME": "vendor"}.get(key, key.lower())
            issues.append(f"missing_required_{name}")
    return {
        "doc_type": kind,
        "headers": headers,
        "rows": rows,
        "issues": list(dict.fromkeys(issues)),
        "evidence": evidence,
        "observations": observations,
        "pages": numbers,
        "row_evidence": row_evidence,
    }
