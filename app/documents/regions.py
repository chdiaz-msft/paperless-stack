"""Locate reviewed values on text-layer source pages, for review highlights.

Extraction keeps only evidence page numbers. Positions are found at review time
from the stored PDF and are only returned when unambiguous: on the value's
labelled line, in its table column, or as the page's single exact match.
Rectangles are unrotated PDF points from the crop box's top-left corner.
"""

import pymupdf

from . import extraction

_COLUMNS = {
    "LINE_NUMBER": 0, "INTERNAL_PRODUCT_NUMBER": 1, "VENDOR_ITEM_NUMBER": 2,
    "ORDERED_QUANTITY": 3, "INVOICED_QUANTITY": 3, "UOM": 4, "UNIT_PRICE": 5,
    "DISCOUNT_PERCENT": 6, "DISCOUNT_AMOUNT": 6, "LINE_AMOUNT": 7,
}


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
    rects = [boxes[i] for i in range(start, end) if not text[i].isspace()]
    if not rects:
        return None
    return [round(value, 2) for value in (min(r[0] for r in rects), min(r[1] for r in rects),
                                          max(r[2] for r in rects), max(r[3] for r in rects))]


def _union(*rects):
    rects = [r for r in rects if r]
    return [min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects)] if rects else None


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
    return [round(v, 2) for v in hits[0]] if len(hits) == 1 else None


def _cells(text):
    """Character ranges of the `|`-separated parts of a table line."""
    ranges, start = [], 0
    for index, char in enumerate(text):
        if char == "|":
            ranges.append((start, index))
            start = index + 1
    ranges.append((start, len(text)))
    return ranges


def _row(lines, row):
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
    cells = {key: rect for key, rect in cells.items() if rect}
    return {"page": row["page"], "rect": _union(_box(line), cells.get("DESCRIPTION")), "cells": cells}


def locate(data, analysis, current):
    """Regions for a review snapshot: {"headers": {key: {value: {page, rect}}}, "rows": {id: {...}}}."""
    regions = {"headers": {}, "rows": {}}
    # Sources analysed before `method` was recorded only ever used the text layer.
    readable = {n for n in current["pages"]
                if 0 < n <= len(analysis) and analysis[n - 1].get("text")
                and analysis[n - 1].get("method", "embedded") == "embedded"}
    if not readable:
        return regions
    try:
        pdf = pymupdf.open(stream=data, filetype="pdf")
    except extraction._PDF_ERRORS:
        return regions
    with pdf:
        cache = {}

        def page_lines(number):
            if number not in cache:
                page = pdf[number - 1]
                cache[number] = (page, _lines(page))
            return cache[number]

        try:
            evidence = current.get("evidence") or {}
            links = {link["key"]: link.get("page") for link in current.get("po_links", [])}
            for key, value in (current.get("headers") or {}).items():
                values = value if isinstance(value, list) else [value]
                for item in values:
                    if not isinstance(item, str) or not item.strip():
                        continue
                    number = (links.get(item) if key == "PO_NUMBER" else None) or evidence.get(key)
                    if number not in readable:
                        continue
                    page, lines = page_lines(number)
                    rect = _labelled(lines, key, item) or _search(page, item)
                    if rect:
                        regions["headers"].setdefault(key, {})[item] = {"page": number, "rect": rect}
            for row in current.get("rows", []):
                if row.get("id") and row.get("page") in readable:
                    found = _row(page_lines(row["page"])[1], row)
                    if found:
                        regions["rows"][row["id"]] = found
        except extraction._PDF_ERRORS:
            return {"headers": {}, "rows": {}}
    return regions
