"""Text-layer and optional offline OCR extraction for the two synthetic layouts."""

import re
from dataclasses import dataclass
from datetime import date

import numpy
import pymupdf
import zxingcpp


ROW_FIELDS = (
    "LINE_NUMBER", "INTERNAL_PRODUCT_NUMBER", "VENDOR_ITEM_NUMBER", "DESCRIPTION",
    "ORDERED_QUANTITY", "PICKED_QUANTITY", "SHIPPED_QUANTITY", "BACKORDERED_QUANTITY",
    "INVOICED_QUANTITY", "RECEIVED_QUANTITY", "UOM", "UNIT_PRICE", "DISCOUNT_PERCENT",
    "DISCOUNT_AMOUNT", "LINE_AMOUNT", "CURRENCY", "BIN_LOCATION", "LINE_WEIGHT",
)
_FIELDS = {
    "Purchase Order": ("TOTAL_AMOUNT",),
    "Invoice": ("DOC_ID", "TOTAL_AMOUNT"),
    "Packing List": ("SHIPMENT_NO",),
    "Bill of Lading": ("BOL_NUMBER",),
    "Pick List": (),
    "Overstock Sheet": (),
}
REQUIRED = {kind: ["PO_NUMBER", "VENDOR_NAME", "DOC_DATE", *fields]
            for kind, fields in _FIELDS.items()}
_TITLES = {name.casefold(): name for name in REQUIRED}
_TITLES["packing slip"] = "Packing List"
TYPED_DECIMAL = re.compile(r"[+-]?[0-9]{1,16}(?:\.[0-9]{1,8})?")
_TABLE = "Line | Product | Vendor item | Quantity | UOM | Unit price | Discount % | Amount"
_DISCOUNTS = {_TABLE.casefold(): "DISCOUNT_PERCENT",
              _TABLE.replace("Discount %", "Discount amount").casefold(): "DISCOUNT_AMOUNT"}
_ADJUSTMENTS = {"TAX", "FREIGHT", "CHARGES", "ROUNDING"}
_DESCRIPTION_CONTINUED = re.compile(r"^description continued:\s*(.+)$", re.I)
_PDF_ERRORS = (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase)
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
PLACEHOLDERS = {"IN BODY", "N/A", "NA", "UNKNOWN", "TBD", "-", "NONE", "NULL",
                "NOT AVAILABLE", "NOT PROVIDED", "SEE BODY", "NOT APPLICABLE"}


# A QR sticker or stamp on the first page of each document in a scanned stack.
# "DLAB-DOC" alone, or "DLAB-DOC:<n>" for numbered stickers (n checks for gaps).
QR_PREFIX = "DLAB-DOC"
_QR = re.compile(r"DLAB-DOC(?::([0-9]{1,9}))?")
_QR_DPI = 150


def qr_payload(number=None):
    return QR_PREFIX if number is None else f"{QR_PREFIX}:{number:04d}"


def _qr(page):
    """Return the document-start QR payload on a page, or None."""
    pixmap = page.get_pixmap(dpi=_QR_DPI, colorspace=pymupdf.csGRAY)
    image = numpy.frombuffer(pixmap.samples, dtype=numpy.uint8).reshape(pixmap.height, pixmap.stride)
    for code in zxingcpp.read_barcodes(image[:, :pixmap.width], formats=zxingcpp.BarcodeFormat.QRCode):
        if _QR.fullmatch(code.text.strip()):
            return code.text.strip()
    return None


def placeholder(value):
    return " ".join(value.upper().split()) in PLACEHOLDERS


def valid_identifier(value):
    return not placeholder(value) and bool(_IDENTIFIER.fullmatch(value))


def valid_date(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def canonical_type(value):
    return _TITLES.get(value.strip().casefold(), "")


def _offline_ocr(page):
    """Use only the locally installed Windows English language capability."""
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import Buffer
    except ImportError:
        return ""
    engine = OcrEngine.try_create_from_language(Language("en-US"))
    if not engine:
        return ""
    rect = page.rect
    scale = min(2, (OcrEngine.max_image_dimension - 1) / max(rect.width, rect.height))
    matrix = pymupdf.Matrix(scale, scale)
    if rect.width > rect.height:
        matrix.prerotate(-90)
    pixels = page.get_pixmap(matrix=matrix, colorspace=pymupdf.csGRAY)
    buffer = Buffer(pixels.width * pixels.height)
    buffer.length = buffer.capacity
    memoryview(buffer)[:] = pixels.samples_mv
    with SoftwareBitmap.create_copy_from_buffer(
        buffer, BitmapPixelFormat.GRAY8, pixels.width, pixels.height
    ) as bitmap:
        result = engine.recognize_async(bitmap).get()
        return "\n".join(line.text for line in result.lines).strip()


def _verified_continuation(page, text):
    """Resolve tightly spaced OCR cells only on an exact synthetic raster match.

    Windows OCR often merges pipes and digits. Use the previous printed invoice
    as a candidate layout and OCR-read item numbers as substitutions. Never
    accept copied values if even one pixel from the title down differs.
    """
    if not page.number or "Invoice" not in text.splitlines():
        return ""
    previous = page.parent[page.number - 1]
    images = page.get_images()
    if (len(images) != 1 or page.rect.width <= page.rect.height
            or previous.rect.height != page.rect.width or previous.rect.width != page.rect.height):
        return ""
    xref, _, width, height = images[0][:4]
    if (width * height > 4_000_000 or page.get_drawings()
            or [rect.irect for rect in page.get_image_rects(xref)] != [page.rect.irect]):
        return ""
    spans = [span for block in previous.get_text("dict", flags=0)["blocks"]
             for line in block.get("lines", []) for span in line["spans"]]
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
        for span, value in zip(spans[start:], lines[start:]):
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


class InvalidPDF(ValueError):
    """An input problem with a message safe to display to the uploader."""


def analyze(data: bytes, on_page=None):
    """Preserve page positions even where embedded text cannot be read.

    on_page(done, total) is called after each page so callers can report progress.
    """
    try:
        pdf = pymupdf.open(stream=data, filetype="pdf")
    except _PDF_ERRORS as error:
        raise InvalidPDF("Unreadable PDF") from error
    pages = []
    with pdf:
        if pdf.needs_pass or pdf.is_encrypted or pdf.metadata.get("encryption"):
            raise InvalidPDF("Encrypted PDF")
        if not pdf.is_pdf or not pdf.page_count:
            raise InvalidPDF("Expected a nonempty PDF")
        for index in range(pdf.page_count):
            issues = []
            rotation = None
            method = "embedded"
            qr = None
            try:
                page = pdf[index]
                rotation = page.rotation
                qr = _qr(page)
                text = page.get_text().strip()
                if not text:
                    method = "none"
                    if page.get_images():
                        issues.append("image_only")
                        try:
                            text = _offline_ocr(page)
                            if text:
                                method = "offline_ocr"
                                if page.rect.width > page.rect.height:
                                    rotation = (rotation + 90) % 360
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
            pages.append({"text": text, "issues": issues, "rotation": rotation,
                          "method": method if text else "none", "qr": qr})
            if on_page:
                on_page(index + 1, pdf.page_count)
    return pages


def _lines(page):
    return [line.strip() for line in page["text"].splitlines() if line.strip()]


def _labels(lines):
    for line in lines:
        key, sep, value = line.partition(":")
        if sep and value.strip():
            key = key.strip().upper()
            yield "PO_NUMBER" if key == "CUSTOMER PO" else key, value.strip()


def _titles(lines):
    return {_TITLES[line.casefold()] for line in lines if line.casefold() in _TITLES}


_IDENTITY = {"Purchase Order": "PO_NUMBER", "Invoice": "DOC_ID",
             "Bill of Lading": "BOL_NUMBER", "Packing List": "SHIPMENT_NO"}
_BOUNDARY_FIELDS = {"VENDOR_NAME", "DOC_DATE", "TOTAL_AMOUNT", *_IDENTITY.values()}
_PAGE = re.compile(r"^page\s+(\d{1,4})(?:\s*(?:of|/)\s*(\d{1,4}))?$", re.I | re.M)
_CONTINUED = re.compile(r"^(?:terms (?:and|&) conditions|continu(?:ed|ation))\b", re.I | re.M)
_REFERENCE = re.compile(r"\bcontinuation of (PO|purchase order|invoice)\s*[:#]?\s+([\w-]+)", re.I)
_ROW_ID = re.compile(r"^(\d{1,10})\s*\|([^|\n]+)\|([^|\n]+)\|", re.M)


@dataclass
class _Boundary:
    kind: str
    labels: dict
    position: int
    total: int
    continuation: bool
    rows: list

    def compatible(self, other):
        return ((not other.kind or other.kind == self.kind)
                and all(self.labels.get(k, v) == v for k, v in other.labels.items())
                and (not other.position or other.position == (self.position or 1) + 1)
                and (not other.total or not self.total or other.total == self.total))

    def repeated(self, other):
        key = _IDENTITY.get(self.kind)
        value = self.labels.get(key, "")
        return (self.kind == other.kind and value.upper() not in PLACEHOLDERS
                and _IDENTIFIER.fullmatch(value) and value == other.labels.get(key))


def _ambiguous(page):
    if "ambiguous_boundary" not in page["issues"]:
        page["issues"].append("ambiguous_boundary")


def _boundary(page):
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
    if (len(titles) > 1 or any(labels.get(k, v) != v for k, v in _labels(lines))
            or (not titles and not continuation and text)
            or (marker and (not position or (marker[2] and position > total)))):
        _ambiguous(page)
    return _Boundary(next(iter(titles), ""), labels, position, total, continuation,
                     [(int(n), product.strip(), item.strip()) for n, product, item in _ROW_ID.findall(text)])


def propose(pages, expected=None):
    """Split a stack at QR stickers when any are present; otherwise join compatible pages."""
    if any(page.get("qr") for page in pages):
        return _propose_qr(pages, expected)
    return _propose_heuristic(pages)


def _flag(pages, group, note):
    _ambiguous(pages[group[0] - 1])
    pages[group[0] - 1].setdefault("boundary_note", note)


def _propose_qr(pages, expected):
    """Each QR page starts a document. Those boundaries are confirmed, not proposed,
    unless the stickers themselves disagree with the expected count or numbering."""
    for page in pages:
        # The sticker decides grouping; text heuristics no longer mark boundaries.
        if "ambiguous_boundary" in page["issues"]:
            page["issues"].remove("ambiguous_boundary")
        page.pop("boundary_note", None)
    groups = []
    for number, page in enumerate(pages, 1):
        if page.get("qr") or not groups:
            groups.append([number])
        else:
            groups[-1].append(number)
    stickered = groups if pages[0].get("qr") else groups[1:]
    if not pages[0].get("qr"):
        _flag(pages, groups[0], "No QR sticker on the first page of the stack.")
    numbers = [_QR.fullmatch(pages[g[0] - 1]["qr"])[1] for g in stickered]
    if all(numbers):
        numbers = [int(n) for n in numbers]
        for index in range(1, len(numbers)):
            previous, current = numbers[index - 1], numbers[index]
            if current == previous + 1:
                continue
            if current > previous + 1:
                _flag(pages, stickered[index - 1],
                      f"QR stickers jump from {previous} to {current}: a sticker may be missing or unreadable.")
            else:
                note = f"QR sticker {current} follows {previous}: duplicate or out-of-order sticker."
                _flag(pages, stickered[index - 1], note)
                _flag(pages, stickered[index], note)
    if expected and len(groups) != expected:
        note = f"Expected {expected} documents but found {len(groups)} QR-marked segments."
        for item in groups:
            _flag(pages, item, note)
    return groups


def _propose_heuristic(pages):
    """Join compatible adjacent pages, retaining uncertain boundaries for review."""
    groups = []
    parent = None
    for number, page in enumerate(pages, 1):
        current = _boundary(page)
        verified = "ocr_continuation_review" in page["issues"]
        readable = not page["issues"] or (verified and set(page["issues"]) <= {
            "image_only", "ocr_continuation_review"})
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
        if join:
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


def _po_numbers(value, issues):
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


def table_context(pages, numbers):
    """Independently count printed slots, even when a response drops a damaged row."""
    minimum, amounts, currencies, issues = {}, {}, set(), []
    for position, number in enumerate(numbers, 1):
        lines = _lines(pages[number - 1])
        marker = _PAGE.search("\n".join(lines))
        if marker and (int(marker[1]) != position or marker[2] and int(marker[2]) != len(numbers)):
            issues.append(f"Page {number}: incomplete page sequence.")
        slots = sum("|" in line and line.casefold() not in _DISCOUNTS
                    and not line.casefold().startswith("subtotal") for line in lines)
        if any(_DESCRIPTION_CONTINUED.match(line) for line in lines):
            slots += 1
        no_items = any(re.match(r"^terms (and|&) conditions\b", line, re.I) for line in lines)
        minimum[str(number)] = slots or (0 if no_items else 1)
        for key, value in _labels(lines):
            if key == "CURRENCY":
                currencies.add(value.split()[0].upper())
            if key in _ADJUSTMENTS:
                if not TYPED_DECIMAL.fullmatch(value) or key in amounts and amounts[key]["value"] != value:
                    issues.append(f"Page {number}: invalid or conflicting {key}.")
                else:
                    amounts.setdefault(key, {"value": value, "page": number})
    if len(currencies) > 1:
        issues.append("Conflicting document currencies.")
    return {"minimum": minimum, "adjustments": amounts, "issues": issues,
            "currency": next(iter(currencies)) if len(currencies) == 1 else None}


def _rows(lines, number, kind, issues):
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
        if index == description_index or "|" not in line and (not discount or ":" in line):
            continue
        parts = [part.strip() for part in line.split("|")]
        if not discount or len(parts) != 8 or not parts[0].isdigit():
            issues.append("uncertain_row")
            continue
        row = dict.fromkeys(ROW_FIELDS)
        row.update(page=number, LINE_NUMBER=parts[0], INTERNAL_PRODUCT_NUMBER=parts[1],
                   VENDOR_ITEM_NUMBER=parts[2], UOM=parts[4], CURRENCY=currency)
        for field, column in ((quantity, 3), ("UNIT_PRICE", 5), (discount, 6),
                              ("LINE_AMOUNT", 7)):
            if TYPED_DECIMAL.fullmatch(parts[column]):
                row[field] = parts[column]
            elif field != discount or parts[column] not in ("", "-"):
                issues.append("uncertain_row")
        description = lines[index + 1] if index + 1 < len(lines) else ""
        if (description and "|" not in description and ":" not in description
                and not description.casefold().startswith("subtotal")):
            row["DESCRIPTION"] = description
            description_index = index + 1
        yield row


def extract(pages, numbers, forced_type=None):
    """Extract one proposed or corrected group, preserving the supplied page order."""
    numbers = list(numbers)
    if len(set(numbers)) != len(numbers) or any(not 1 <= n <= len(pages) for n in numbers):
        raise ValueError("Expected unique, 1-based source page numbers")
    selected = [(number, _lines(pages[number - 1])) for number in numbers]
    issues = [issue for number, _ in selected for issue in pages[number - 1]["issues"]]
    titles = set()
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
    headers = dict.fromkeys(("VENDOR_NAME", "DOC_DATE", *_FIELDS.get(kind, ())))
    headers.update(DOC_TYPE=kind or None, PO_NUMBER=[])
    evidence = {}
    observations = {}
    rows = []
    row_evidence = []
    conflicts = set()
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
            if key == "PO_NUMBER":
                value = _po_numbers(value, issues)
                if not value:
                    conflicts.add(key)
                    continue
            elif placeholder(value):
                issues.append(f"placeholder_{key.lower()}")
                conflicts.add(key)
                continue
            elif ((key == "DOC_DATE" and not valid_date(value))
                  or (key in {"DOC_ID", "BOL_NUMBER", "SHIPMENT_NO"} and not valid_identifier(value))
                  or len(value) > 1000):
                issues.append(f"invalid_{key.lower()}")
                conflicts.add(key)
                continue
            elif key == "TOTAL_AMOUNT" and not TYPED_DECIMAL.fullmatch(value):
                issues.append("invalid_total")
                conflicts.add(key)
                continue
            if key in evidence and headers[key] != value:
                issues.append("conflicting_po" if key == "PO_NUMBER" else f"conflicting_{key.lower()}")
                conflicts.add(key)
                continue
            headers[key] = value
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
    for key, value in headers.items():
        if not value and key != "DOC_TYPE":
            name = {"PO_NUMBER": "po", "DOC_DATE": "date", "VENDOR_NAME": "vendor"}.get(key, key.lower())
            issues.append(f"missing_required_{name}")
    return {"doc_type": kind, "headers": headers, "rows": rows,
            "issues": list(dict.fromkeys(issues)), "evidence": evidence,
            "observations": observations, "pages": numbers, "row_evidence": row_evidence}
