"""Locate reviewed values on source pages, for review highlights.

Extraction keeps only evidence page numbers. Positions are found at review time
from the stored PDF, never written back, and only returned when unambiguous.

Text-layer pages: the value on its labelled line, in its table column, or the
page's single exact match.

Scanned pages: Windows' installed English OCR is run once per page at each
quarter turn, keeping the reading that best agrees with the page's stored text
(so sideways scans are read upright). Printed forms differ from stored values
(13MAR26, 12,180.48, BOSTIK INC), so dates, amounts and text are compared in
normalised form. Line-item values must sit on the same printed row as the row's
product number. A value printed up to three times is outlined everywhere.

Rectangles are unrotated PDF points from the crop box's top-left corner.
"""

import re
import threading
from collections import OrderedDict
from datetime import date
from decimal import Decimal, InvalidOperation

import pymupdf

from . import extraction

_COLUMNS = {
    "LINE_NUMBER": 0, "INTERNAL_PRODUCT_NUMBER": 1, "VENDOR_ITEM_NUMBER": 2,
    "ORDERED_QUANTITY": 3, "INVOICED_QUANTITY": 3, "UOM": 4, "UNIT_PRICE": 5,
    "DISCOUNT_PERCENT": 6, "DISCOUNT_AMOUNT": 6, "LINE_AMOUNT": 7,
}
NUMBERS = {key for key in extraction.ROW_FIELDS if key.endswith("_QUANTITY")} | {
    "UNIT_PRICE", "LINE_AMOUNT", "DISCOUNT_AMOUNT", "DISCOUNT_PERCENT", "LINE_WEIGHT", "TOTAL_AMOUNT"}
_MOST = 3  # More printed copies than this is not a location.


def _empty():
    return {"headers": {}, "rows": {}, "orientation": {}}


def _round(rect):
    return [round(value, 2) for value in rect]


def _union(rects):
    rects = [r for r in rects if r]
    return [min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects)] if rects else None


# --- Text-layer pages ---------------------------------------------------------

def _lines(page):
    """Each text line, in extraction order, with one bounding box per character."""
    lines = []
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            chars = [char for span in line["spans"] for char in span["chars"]]
            text = "".join(char["c"] for char in chars)
            if text.strip():
                lines.append((text, [char["bbox"] for char in chars]))
    return lines


def _box(line, start=0, end=None):
    """Union of the visible characters in line[start:end], or None."""
    text, boxes = line
    end = len(text) if end is None else end
    rect = _union([boxes[i] for i in range(start, end) if not text[i].isspace()])
    return _round(rect) if rect else None


def _label(text):
    """(field key, offset of the value) for a `LABEL: value` line, as extraction._labels reads it."""
    key, sep, value = text.partition(":")
    if not sep or not value.strip():
        return None, None
    key = key.strip().upper()
    return ("PO_NUMBER" if key == "CUSTOMER PO" else key), len(text) - len(value)


def _labelled(lines, key, value):
    """The value on its labelled line; the whole value part if one such line holds a normalised value."""
    candidates = [(line, offset) for line in lines
                  for found, offset in [_label(line[0])] if found == key]
    exact = [(line, line[0].find(value, offset)) for line, offset in candidates
             if value and line[0].find(value, offset) >= 0]
    if len(exact) == 1:
        line, at = exact[0]
        return _box(line, at, at + len(value))
    if not exact and len(candidates) == 1:
        return _box(*candidates[0])
    return None


def _search(page, value):
    hits = page.search_for(value) if value and value.strip() else []
    return _round(hits[0]) if len(hits) == 1 else None


def _cells(text):
    """Character ranges of the `|`-separated parts of a table line."""
    ranges, start = [], 0
    for index, char in enumerate(text):
        if char == "|":
            ranges.append((start, index))
            start = index + 1
    ranges.append((start, len(text)))
    return ranges


def _text_header(page, lines, key, value):
    rect = _labelled(lines, key, value) or _search(page, value)
    return [rect] if rect else []


def _text_row(lines, row):
    """The table line (and following description line) printing this row."""
    matches = []
    for index, line in enumerate(lines):
        ranges = _cells(line[0])
        parts = [line[0][a:b].strip() for a, b in ranges]
        if (len(parts) == 8 and parts[0] == (row.get("LINE_NUMBER") or "").strip()
                and parts[1] == (row.get("INTERNAL_PRODUCT_NUMBER") or "").strip()):
            matches.append((index, ranges))
    if len(matches) != 1:
        return None
    index, ranges = matches[0]
    line = lines[index]
    cells = {key: _box(line, *ranges[column]) for key, column in _COLUMNS.items() if row.get(key)}
    after = lines[index + 1] if index + 1 < len(lines) else None
    if (after and "|" not in after[0] and ":" not in after[0]
            and not after[0].strip().casefold().startswith("subtotal")):
        cells["DESCRIPTION"] = _box(after)
    if row.get("CURRENCY"):
        cells["CURRENCY"] = _labelled(lines, "CURRENCY", row["CURRENCY"])
    cells = {key: [rect] for key, rect in cells.items() if rect}
    rect = _union([_box(line), *cells.get("DESCRIPTION", [])])
    return {"page": row["page"], "rects": [rect], "cells": cells}


# --- Scanned pages ------------------------------------------------------------

_cache = OrderedDict()
_lock = threading.Lock()


def _compact(text):
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def _tokens(text):
    return {token for token in map(_compact, text.split()) if len(token) >= 3}


def _recognize(page, angle):
    """OCR words at a quarter turn: (text, OCR line, upright box, unrotated page rect)."""
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import Buffer

    engine = OcrEngine.try_create_from_language(Language("en-US"))
    if not engine:
        return []
    # Fax-resolution scans lose too much below roughly their native resolution.
    longest = max(page.rect.width, page.rect.height)
    scale = min(3, (OcrEngine.max_image_dimension - 1) / longest)
    matrix = pymupdf.Matrix(scale, scale).prerotate(angle)
    pixels = page.get_pixmap(matrix=matrix, colorspace=pymupdf.csGRAY)
    buffer = Buffer(pixels.width * pixels.height)
    buffer.length = buffer.capacity
    memoryview(buffer)[:] = pixels.samples_mv
    with SoftwareBitmap.create_copy_from_buffer(
        buffer, BitmapPixelFormat.GRAY8, pixels.width, pixels.height
    ) as bitmap:
        result = engine.recognize_async(bitmap).get()
    back = ~matrix * page.derotation_matrix
    words = []
    for number, line in enumerate(result.lines):
        for word in line.words:
            b = word.bounding_rect
            upright = (pixels.x + b.x, pixels.y + b.y, pixels.x + b.x + b.width, pixels.y + b.y + b.height)
            rect = pymupdf.Rect(upright) * back
            words.append((word.text, number, upright, _round(rect.normalize())))
    return words


def _read(page, hint):
    """The best quarter turn's words and its clockwise display angle."""
    expected = _tokens(hint)
    best = (-1, 0, [])
    for angle in (0, 90, 270, 180):
        words = _recognize(page, angle)
        found = [_compact(word[0]) for word in words]
        score = (sum(token in expected for token in found) if expected
                 else sum(len(token) >= 3 for token in found))
        if score > best[0]:
            best = (score, angle, words)
    return best[1], best[2]


def _ocr(page, key, hint):
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    try:
        found = _read(page, hint)
    except (ImportError, OSError, *extraction._PDF_ERRORS):
        found = (0, [])
    with _lock:
        _cache[key] = found
        while len(_cache) > 128:
            _cache.popitem(last=False)
    return found


def _number(text):
    text = text.strip().lstrip("$").rstrip(".,:;").replace(",", "")
    if not extraction.TYPED_DECIMAL.fullmatch(text):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _date_forms(value):
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return set()
    month = day.strftime("%b").upper()
    d, m, y, yy = day.day, day.month, day.year, day.strftime("%y")
    forms = {f"{d:02d}{month}{yy}", f"{d}{month}{yy}", f"{d:02d}{month}{y}", f"{d}{month}{y}",
             f"{month}{d}{y}", f"{month}{d:02d}{y}", f"{month}{d}{yy}",
             f"{m:02d}{d:02d}{yy}", f"{m}{d}{yy}", f"{m:02d}{d:02d}{y}", f"{m}{d}{y}",
             f"{d:02d}{m:02d}{y}", f"{y}{m:02d}{d:02d}"}
    return {_compact(form) for form in forms}


def _find(words, key, value):
    """Rects of every printed copy of value among words, as runs on one OCR line."""
    if key in NUMBERS:
        wanted = _number(value)
        if wanted is None:
            return []
        return [rect for text, _, _, rect in words if _number(text) == wanted]
    forms = _date_forms(value) if key == "DOC_DATE" else {_compact(value)}
    forms.discard("")
    if not forms:
        return []
    longest = max(len(value.split()), 3) + 1
    matches = []
    for start in range(len(words)):
        joined = ""
        for end in range(start, min(start + longest, len(words))):
            if words[end][1] != words[start][1]:
                break
            joined += _compact(words[end][0])
            if joined in forms:
                matches.append(_round(_union([w[3] for w in words[start:end + 1]])))
                break
            if not any(form.startswith(joined) for form in forms):
                break
    if matches or key == "DOC_DATE":
        return matches
    # OCR often damages one word of a name (BOSTIK [NC): fall back to its longest word.
    word = max(map(_compact, value.split()), key=len, default="")
    return [rect for text, _, _, rect in words if len(word) >= 4 and _compact(text) == word]


def _limit(rects):
    return rects if 0 < len(rects) <= _MOST else []


def _band(words, anchor):
    """Words on the same printed row as the anchor word, in upright coordinates."""
    top, bottom = anchor[2][1], anchor[2][3]
    slack = (bottom - top) * 0.6
    return sorted((w for w in words if top - slack <= (w[2][1] + w[2][3]) / 2 <= bottom + slack),
                  key=lambda w: (w[1], w[2][0]))


def _ocr_row(words, row):
    for key in ("INTERNAL_PRODUCT_NUMBER", "VENDOR_ITEM_NUMBER"):
        value = _compact(row.get(key) or "")
        anchors = [w for w in words if value and _compact(w[0]) == value]
        if len(anchors) == 1:
            break
    else:
        return None
    band = _band(words, anchors[0])
    cells = {}
    for key in extraction.ROW_FIELDS:
        if row.get(key) and key != "CURRENCY":
            rects = _limit(_find(band, key, row[key]))
            if rects:
                cells[key] = rects
    return {"page": row["page"], "rects": [_round(_union([w[3] for w in band]))], "cells": cells}


# --- Entry point --------------------------------------------------------------

def locate(data, analysis, current, source_key=""):
    """Regions for a review snapshot.

    {"headers": {key: {value: {page, rects}}}, "rows": {id: {page, rects, cells: {key: rects}}},
     "orientation": {page: clockwise quarter turn that shows a scanned page upright}}
    """
    regions = _empty()
    pages = [n for n in current["pages"] if 0 < n <= len(analysis)]
    if not pages:
        return regions
    try:
        pdf = pymupdf.open(stream=data, filetype="pdf")
    except extraction._PDF_ERRORS:
        return regions
    with pdf:
        loaded = {}

        def page_data(number):
            """("text", lines) for a text-layer page, ("ocr", words) for a scan, or None."""
            if number not in loaded:
                info = analysis[number - 1]
                page = pdf[number - 1]
                method = info.get("method", "embedded" if info.get("text") else "none")
                if method == "embedded" and info.get("text"):
                    loaded[number] = ("text", page, _lines(page))
                elif "image_only" in info.get("issues", []):
                    angle, words = _ocr(page, (source_key, number), info.get("text", ""))
                    if angle:
                        regions["orientation"][str(number)] = angle
                    loaded[number] = ("ocr", page, words) if words else None
                else:
                    loaded[number] = None
            return loaded[number]

        try:
            evidence = current.get("evidence") or {}
            links = {link["key"]: link.get("page") for link in current.get("po_links", [])}
            for key, value in (current.get("headers") or {}).items():
                for item in value if isinstance(value, list) else [value]:
                    if not isinstance(item, str) or not item.strip():
                        continue
                    number = (links.get(item) if key == "PO_NUMBER" else None) or evidence.get(key)
                    found = page_data(number) if number in pages else None
                    if not found:
                        continue
                    kind, page, content = found
                    rects = (_text_header(page, content, key, item) if kind == "text"
                             else _limit(_find(content, key, item)))
                    if rects:
                        regions["headers"].setdefault(key, {})[item] = {"page": number, "rects": rects}
            for row in current.get("rows", []):
                found = page_data(row.get("page")) if row.get("id") and row.get("page") in pages else None
                if not found:
                    continue
                kind, _, content = found
                located = _text_row(content, row) if kind == "text" else _ocr_row(content, row)
                if located:
                    regions["rows"][row["id"]] = located
        except extraction._PDF_ERRORS:
            return _empty()
    return regions
