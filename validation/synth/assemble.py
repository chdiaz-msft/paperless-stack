"""Assemble rendered documents into source files and derive their ground truth."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import io
from pathlib import Path

import fitz
import numpy as np
from PIL import Image

from . import layouts_ap, layouts_po
from .model import CELLS, DECIMAL_CELLS, field_value, required_headers
from .pen import LETTER, Doc, Out, Pen
from .scan import Scan, place, rasterize

LAYOUTS = {name: getattr(layouts_po, name) for name in (
    "buyer_po", "buyer_pick", "buyer_overstock", "inv_classic", "inv_material", "inv_edi", "inv_sales",
    "inv_grid", "inv_modern", "pack_summary", "pack_lots", "pack_landscape", "pack_dotmatrix", "pack_slip",
    "bol_vics", "bol_branded", "delivery_receipt", "vendor_statement", "cert_analysis", "fax_cover",
    "separator_sheet")}
LAYOUTS.update({name: getattr(layouts_ap, name) for name in (
    "freight_bill", "freight_invoice", "equipment_invoice", "vehicle_lease_invoice", "customs_invoice",
    "software_invoice")})

KIND_TYPES = {
    "po": ("po-receiving", "Purchase Order"), "invoice": ("po-receiving", "Invoice"),
    "packing": ("po-receiving", "Packing List"), "bol": ("po-receiving", "Bill of Lading"),
    "pick": ("po-receiving", "Pick List"), "overstock": ("po-receiving", "Overstock Sheet"),
    "unknown": ("po-receiving", None),
    "freight_bill": ("ap", "Freight Bill"), "freight_invoice": ("ap", "Freight Invoice"),
    "ap_invoice": ("ap", "Invoice"),
}
ROW_TYPES = {"Purchase Order", "Invoice"}
MISSING_ISSUE = {"PO_NUMBER": "missing_required_po", "DOC_DATE": "missing_required_date",
                 "VENDOR_NAME": "missing_required_vendor", "DOC_ID": "missing_required_doc_id",
                 "TOTAL_AMOUNT": "missing_required_total", "AMOUNT_DUE": "missing_required_total"}


# ---------------------------------------------------------------------------
# Source description
# ---------------------------------------------------------------------------

@dataclass
class Part:
    doc: Doc
    scan: Scan | None = None                 # None = keep vector (native PDF text)
    page_scans: dict = field(default_factory=dict)   # local page -> Scan | None
    drop: tuple = ()                         # local pages missing from the scan
    duplex: bool = False                     # blank reverse side after every sheet
    pdf_rotate: dict = field(default_factory=dict)   # local page -> /Rotate value


@dataclass
class Blank:
    kind: str = "blank"                      # blank | near-blank | intentional
    scan: Scan | None = None
    reason: str = "blank sheet in scan batch"


@dataclass
class Separator:
    scan: Scan | None = None


@dataclass
class Shared:
    """Several half-page documents (freight bills) printed on one sheet."""
    docs: list
    scan: Scan | None = None


@dataclass
class Repeat:
    """Repeat an earlier final page (duplicate feed)."""
    of_doc: str
    local_page: int
    scan: Scan | None = None


@dataclass
class Source:
    id: str
    path: str
    parts: list
    scenario: str
    tags: list = field(default_factory=list)
    fmt: str = "pdf"                         # pdf | png | jpeg | tiff
    order: list | None = None                # permutation of final page indices (0-based)
    corrupt: str | None = None               # truncate | encrypt-user | encrypt-owner | zero | not-pdf
    intake: tuple = ("accept", None)
    page_rotate: dict = field(default_factory=dict)   # final page -> /Rotate
    notes: str = ""
    metadata_title: str | None = None


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def render_doc(doc: Doc, scratch: fitz.Document) -> Out:
    out = Out(doc, scratch)
    LAYOUTS[doc.layout](out)
    return out


@dataclass
class Entry:
    scratch: int | None
    owner: str | None
    local: int | None
    scan: Scan | None
    disposition: str
    reason: str
    marks: list = field(default_factory=list)
    rotate: int = 0
    blank_kind: str | None = None
    owners: list = field(default_factory=list)   # for shared pages


def _blank_page(scratch, kind, size=LETTER):
    page = scratch.new_page(width=size[0], height=size[1])
    if kind == "intentional":
        Pen(page).text(306, 400, "This page intentionally left blank", 10, align="c")
    elif kind == "near-blank":
        Pen(page).text(560, 770, ".", 6)
    return page.number


def build(source: Source, base: Path, seed_rng):
    scratch = fitz.open()
    outs = {}
    entries = []
    for part in source.parts:
        if isinstance(part, Part):
            out = render_doc(part.doc, scratch)
            outs[part.doc.id] = out
            for local, sp in enumerate(out.pages, 1):
                if local in part.drop:
                    continue
                scan = part.page_scans.get(local, part.scan)
                entries.append(Entry(sp, part.doc.id, local, scan, "document",
                                     f"page {local} of {part.doc.id}", out.marks.get(local, []),
                                     part.pdf_rotate.get(local, 0)))
                if part.duplex:
                    blank = _blank_page(scratch, "near-blank")
                    entries.append(Entry(blank, None, None, scan, "blank", "duplex reverse side (no content)",
                                         blank_kind="near-blank"))
        elif isinstance(part, Blank):
            entries.append(Entry(_blank_page(scratch, part.kind), None, None, part.scan, "blank", part.reason,
                                 blank_kind=part.kind))
        elif isinstance(part, Separator):
            sep = Doc("separator", "separator", "separator_sheet", None, None, None)
            out = render_doc(sep, scratch)
            entries.append(Entry(out.pages[0], None, None, part.scan, "separator", "patch-code separator sheet"))
        elif isinstance(part, Shared):
            page = scratch.new_page(width=612, height=792)
            pen = Pen(page)
            owners = []
            for k, doc in enumerate(part.docs):
                out = Out(doc, scratch)
                out.pages.append(page.number)
                layouts_ap.freight_bill_block(out, pen, 1, 20 + k * 380)
                outs[doc.id] = out
                owners.append(doc.id)
            marks = [m for d in owners for m in outs[d].marks.get(1, [])]
            entries.append(Entry(page.number, None, 1, part.scan, "shared",
                                 f"{len(owners)} documents on one sheet", marks, owners=owners))
        elif isinstance(part, Repeat):
            original = next(e for e in entries if e.owner == part.of_doc and e.local == part.local_page)
            entries.append(Entry(original.scratch, None, None, part.scan or original.scan, "duplicate",
                                 f"duplicate feed of {part.of_doc} page {part.local_page}", original.marks))
        else:
            raise TypeError(part)
    if source.order:
        assert sorted(source.order) == list(range(len(entries))), source.id
        entries = [entries[i] for i in source.order]
    return scratch, outs, entries


def write(source: Source, base: Path):
    rng = np.random.default_rng(int(hashlib.sha256(source.id.encode()).hexdigest()[:12], 16))
    scratch, outs, entries = build(source, base, rng)
    pages_meta = []
    images = []
    final = fitz.open()
    for number, entry in enumerate(entries, 1):
        src_page = scratch[entry.scratch]
        rotation = source.page_rotate.get(number, entry.rotate)
        meta = {"page": number, "disposition": entry.disposition, "reason": entry.reason}
        if entry.scan is None:
            final.insert_pdf(scratch, from_page=entry.scratch, to_page=entry.scratch)
            page = final[-1]
            if rotation:
                page.set_rotation(rotation)
            meta.update(render="vector", text_layer="native" if src_page.get_text().strip() else "none",
                        content_rotation=0, pdf_rotation=rotation, skew_deg=0, dpi=None, color=None,
                        effects=[], annotations=[])
            if source.fmt != "pdf":
                raise ValueError(f"{source.id}: image formats need scanned pages")
        else:
            img, words = rasterize(src_page, entry.marks, entry.scan, rng)
            if source.fmt == "pdf":
                page = place(final, img, entry.scan, words, rng)
                if rotation:
                    page.set_rotation(rotation)
            else:
                images.append(img)
            meta.update(render="photo" if entry.scan.photo else "raster",
                        text_layer=("ocr-" + entry.scan.ocr) if words else "none",
                        content_rotation=entry.scan.rotate, pdf_rotation=rotation, skew_deg=entry.scan.skew,
                        dpi=entry.scan.dpi, color="color" if entry.scan.photo else entry.scan.mode,
                        effects=entry.scan.describe(),
                        annotations=[{"kind": m.kind, "note": m.note} for m in entry.marks] if entry.scan.marks else [])
        w, h = src_page.rect.width, src_page.rect.height
        meta["source_size_pt"] = [round(w), round(h)]
        pages_meta.append(meta)
    target = base / source.path
    target.parent.mkdir(parents=True, exist_ok=True)
    final.set_metadata({"title": source.metadata_title or f"Synthetic validation source {source.id}",
                        "author": "paperless-stack validation corpus generator",
                        "creationDate": "D:20260401000000Z", "modDate": "D:20260401000000Z",
                        "producer": "validation/synth", "creator": "validation/synth"})
    if source.fmt == "pdf":
        data = final.tobytes(garbage=3, deflate=True, no_new_id=True)
        data = corrupt(source, final, data)
    else:
        data = save_images(source, images)
    final.close()
    target.write_bytes(data)
    truth = derive_truth(source, outs, entries, pages_meta)
    scratch.close()
    return data, pages_meta, truth


def corrupt(source, pdf, data):
    kind = source.corrupt
    if kind is None:
        return data
    if kind == "truncate":
        return data[: int(len(data) * 0.55)]
    if kind == "zero":
        return b""
    if kind == "not-pdf":
        return (b"<!DOCTYPE html><html><body><h1>Your document is ready</h1>"
                b"<p>This file was saved from an email link and is not a PDF.</p></body></html>\n")
    if kind in ("encrypt-user", "encrypt-owner"):
        perm = int(fitz.PDF_PERM_ACCESSIBILITY | fitz.PDF_PERM_PRINT)
        user = "validation" if kind == "encrypt-user" else ""
        return pdf.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner-secret", user_pw=user,
                           permissions=perm, garbage=3, deflate=True, no_new_id=True)
    if kind == "broken-xref":
        return data.replace(b"startxref", b"startxrfe", 1)
    raise ValueError(kind)


def save_images(source, images):
    buf = io.BytesIO()
    if source.fmt == "png":
        assert len(images) == 1
        images[0].save(buf, format="PNG", optimize=True)
    elif source.fmt == "jpeg":
        assert len(images) == 1
        images[0].convert("RGB").save(buf, format="JPEG", quality=72, optimize=True)
    elif source.fmt == "tiff":
        frames = [im.convert("1") if im.mode == "1" else im for im in images]
        compression = "group4" if all(im.mode == "1" for im in frames) else "tiff_lzw"
        frames[0].save(buf, format="TIFF", save_all=True, append_images=frames[1:], compression=compression,
                       dpi=(200, 200))
    else:
        raise ValueError(source.fmt)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Ground truth
# ---------------------------------------------------------------------------

def derive_truth(source, outs, entries, pages_meta):
    final_pages = {}
    raster = {}
    for number, entry in enumerate(entries, 1):
        owners = entry.owners or ([entry.owner] if entry.owner else [])
        for owner in owners:
            final_pages.setdefault(owner, {})[entry.local] = number
        if entry.disposition in ("document", "shared"):
            for owner in owners:
                raster[(owner, entry.local)] = entry.scan is not None and entry.scan.marks
    documents = []
    for doc_id, out in outs.items():
        doc = out.doc
        mapping = final_pages.get(doc_id, {})
        collection, doc_type = KIND_TYPES[doc.kind]

        def mp(pages):
            return [mapping[p] for p in pages if p in mapping]

        required = required_headers(collection, doc_type, doc.nature)
        if doc_type is None:
            required = ["PO_NUMBER", "DOC_TYPE", "VENDOR_NAME", "DOC_DATE"]
        headers = {}
        issues = set(doc.issues)
        for name in required:
            if name not in out.headers:
                if name == "DOC_TYPE" and doc_type:
                    out.headers[name] = (doc_type, [1], out.title)
                else:
                    raise ValueError(f"{source.id}/{doc_id}: layout {doc.layout} did not report {name}")
            value, pages, anchor = out.headers[name]
            reason = None
            if anchor == "handwritten":
                pages = [p for p in pages if raster.get((doc_id, p))]
                if not pages:
                    value, reason = None, "handwriting absent in this version of the document"
            evidence = mp(pages)
            if value not in (None, []) and not evidence:
                value, reason = None, "the page carrying this value is missing from the scan"
            if value in (None, []):
                reason = reason or doc.data.get("unavailable", {}).get(name) or (
                    "document type not onboarded" if name == "DOC_TYPE" else "not printed on the document")
                if not issues and name in MISSING_ISSUE:
                    issues.add(MISSING_ISSUE[name])
                elif reason.startswith(("handwriting absent", "the page carrying")) and name in MISSING_ISSUE:
                    issues.add(MISSING_ISSUE[name])
            headers[name] = field_value(value, evidence, anchor, reason)
        phase2 = {name: field_value(value, mp(pages), anchor)
                  for name, (value, pages, anchor) in sorted(out.phase2.items()) if mp(pages)}
        rows = []
        if doc_type in ROW_TYPES:
            present = [(cells, local) for cells, local in out.rows if local in mapping]
            if len(present) < len(out.rows):
                issues.add("missing_pages")
            for order, (cells, local) in enumerate(present, 1):
                page = mapping[local]
                row_cells = {}
                for name in CELLS:
                    value = cells.get(name) if name in out.cells else None
                    if name == "received_quantity":
                        value = None
                    if name in out.cells and value is None:
                        reason = "blank on document"
                    elif name == "received_quantity":
                        reason = "handwritten receipt marks are not receiving evidence"
                    else:
                        reason = "column not printed by this layout"
                    row_cells[name] = field_value(value, [page], f"row {order} {name}", reason)
                rows.append({"id": f"r{order}", "order": order, "pages": [page], "cells": row_cells})
        pages = sorted(set(mapping.values()))
        annotations = sorted({m.note for local, marks in out.marks.items() for m in marks
                              if raster.get((doc_id, local))})
        documents.append({
            "id": doc_id, "pages": pages, "collection": collection, "doc_type": doc_type,
            "doc_nature": doc.nature, "printed_title": out.title, "layout": doc.layout,
            "vendor_profile": doc.vendor.key if doc.vendor else None,
            "headers": headers, "phase2": phase2, "rows": rows, "expected_row_count": len(rows),
            "po_links": sorted(doc.links or []), "issues": sorted(issues),
            "annotations": annotations, "tags": sorted(set(doc.tags)),
        })
    return documents
