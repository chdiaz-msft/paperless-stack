"""Validate the synthetic validation corpus manifest against its files.

    python validation/validate_corpus.py                       # validate validation/corpus/manifest.json
    python validation/validate_corpus.py path/to/manifest.json

Structural validity is not owner approval: every source is synthetic and unreviewed.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
import sys

import fitz
from jsonschema import Draft202012Validator
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from synth.model import CELLS, DECIMAL_CELLS, required_headers  # noqa: E402

PO_FORMAT = re.compile(r"^\d{6}-\d{2}$")
ROW_TYPES = {"Purchase Order", "Invoice"}
CENT = Decimal("0.01")
# PyMuPDF versions disagree on how a non-PDF byte stream fails; the app's pinned
# version (app/requirements.txt) reports "Expected a nonempty PDF".
EQUIVALENT = {"Unreadable PDF": "not a PDF", "Expected a nonempty PDF": "not a PDF"}


def dec(value):
    try:
        result = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def validate(manifest, base: Path):
    schema = json.loads((HERE / "manifest.schema.json").read_text(encoding="utf-8"))
    errors = [f"schema {'/'.join(map(str, e.absolute_path))}: {e.message}"
              for e in Draft202012Validator(schema).iter_errors(manifest)]
    if errors:
        return errors
    self_names = {n.casefold() for n in manifest["self_organizations"]}
    seen_ids, seen_paths, doc_ids = set(), set(), Counter()
    for source in manifest["sources"]:
        sid = source["id"]
        errors += [f"{sid}: duplicate source id"] if sid in seen_ids else []
        errors += [f"{sid}: duplicate path"] if source["path"] in seen_paths else []
        seen_ids.add(sid)
        seen_paths.add(source["path"])
        errors += check_file(source, base)
        errors += check_pages(source)
        for doc in source["documents"]:
            doc_ids[(sid, doc["id"])] += 1
            errors += check_document(sid, source, doc, self_names)
    errors += [f"{sid}/{d}: duplicate document id" for (sid, d), n in doc_ids.items() if n > 1]
    for tag, ids in manifest["coverage"].items():
        missing = set(ids) - seen_ids
        if missing:
            errors.append(f"coverage {tag}: unknown sources {sorted(missing)}")
    return errors


def check_file(source, base):
    sid = source["id"]
    path = (base / source["path"]).resolve()
    if not path.is_relative_to(base.resolve()):
        return [f"{sid}: path escapes the corpus directory"]
    if not path.exists():
        return [f"{sid}: missing file {source['path']}"]
    data = path.read_bytes()
    errors = []
    if len(data) != source["bytes"]:
        errors.append(f"{sid}: byte length {len(data)} != {source['bytes']}")
    if hashlib.sha256(data).hexdigest() != source["sha256"]:
        errors.append(f"{sid}: SHA-256 mismatch")
    fmt, expected = source["format"], source["expected_intake"]
    if fmt == "pdf":
        reason = pdf_rejection(data)
        if expected["lab"] == "accept" and reason:
            errors.append(f"{sid}: expected acceptance but file is '{reason}'")
        if expected["lab"] == "reject" and EQUIVALENT.get(expected["reason"], expected["reason"]) != \
                EQUIVALENT.get(reason, reason):
            errors.append(f"{sid}: expected rejection '{expected['reason']}' but got '{reason}'")
        if not reason and source["page_count"] is not None:
            with fitz.open(stream=data, filetype="pdf") as pdf:
                if pdf.page_count != source["page_count"]:
                    errors.append(f"{sid}: {pdf.page_count} pages != page_count {source['page_count']}")
    else:
        with Image.open(path) as image:
            frames = getattr(image, "n_frames", 1)
            if frames != source["page_count"]:
                errors.append(f"{sid}: {frames} image frames != page_count {source['page_count']}")
            if {"png": "PNG", "jpeg": "JPEG", "tiff": "TIFF"}[fmt] != image.format:
                errors.append(f"{sid}: format is {image.format}, manifest says {fmt}")
        if expected["lab"] != "reject":
            errors.append(f"{sid}: lab intake accepts PDF only")
    return errors


def pdf_rejection(data):
    """Mirror app/documents/extraction.py:analyze() intake checks."""
    try:
        pdf = fitz.open(stream=data, filetype="pdf")
    except Exception:  # noqa: BLE001 - any open failure is an unreadable upload
        return "Unreadable PDF"
    with pdf:
        if pdf.needs_pass or pdf.is_encrypted or pdf.metadata.get("encryption"):
            return "Encrypted PDF"
        if not pdf.is_pdf or not pdf.page_count:
            return "Expected a nonempty PDF"
        if pdf.page_count > 200:
            return "PDF exceeds 200 pages"
    return None


def check_pages(source):
    sid = source["id"]
    pages = source["page_dispositions"]
    if source["page_count"] is None or (source["expected_intake"]["lab"] == "reject" and not pages):
        return [] if not pages and not source["documents"] else [f"{sid}: rejected source must not describe pages"]
    errors = []
    if Counter(p["page"] for p in pages) != Counter(range(1, source["page_count"] + 1)):
        errors.append(f"{sid}: page dispositions must cover every page exactly once")
    owned = Counter()
    shared = {p["page"] for p in pages if p["disposition"] == "shared"}
    for doc in source["documents"]:
        owned.update(doc["pages"])
    content = {p["page"] for p in pages if p["disposition"] in ("document", "shared")}
    if set(owned) != content:
        errors.append(f"{sid}: document pages {sorted(set(owned) ^ content)} disagree with dispositions")
    for page, n in owned.items():
        if n > 1 and page not in shared:
            errors.append(f"{sid}: page {page} claimed by {n} documents but not marked shared")
    for page in shared:
        if owned[page] < 2:
            errors.append(f"{sid}: shared page {page} has fewer than two documents")
    for p in pages:
        if p["render"] == "vector" and (p["dpi"] or p["annotations"]):
            errors.append(f"{sid}: vector page {p['page']} cannot carry dpi or handwriting")
    return errors


def check_field(label, field, pages):
    errors = []
    if not set(field["pages"]) <= set(pages):
        errors.append(f"{label}: evidence outside document pages")
    if field["value"] in (None, []):
        if not field["unavailable_reason"]:
            errors.append(f"{label}: unavailable value needs a reason")
        if field["pages"] or field["anchor"]:
            errors.append(f"{label}: unavailable value cannot cite evidence")
    else:
        if not field["pages"] or not field["anchor"]:
            errors.append(f"{label}: value needs page and anchor evidence")
        if field["unavailable_reason"] is not None:
            errors.append(f"{label}: available value cannot carry an unavailable reason")
    return errors


def check_document(sid, source, doc, self_names):
    gid = f"{sid}/{doc['id']}"
    errors = []
    if not set(doc["pages"]) <= set(range(1, (source["page_count"] or 0) + 1)):
        errors.append(f"{gid}: pages outside source")
    kind = doc["doc_type"]
    required = ["PO_NUMBER", "DOC_TYPE", "VENDOR_NAME", "DOC_DATE"] if kind is None else \
        required_headers(doc["collection"], kind, doc["doc_nature"])
    if set(doc["headers"]) != set(required):
        errors.append(f"{gid}: header set {sorted(doc['headers'])} != required {sorted(required)}")
    if doc["headers"].get("DOC_TYPE", {}).get("value") != kind:
        errors.append(f"{gid}: DOC_TYPE header disagrees with doc_type")
    if kind is None and "unknown_type" not in doc["issues"]:
        errors.append(f"{gid}: unknown type requires the unknown_type issue")
    if (doc["collection"] == "ap") != (kind in ("Freight Bill", "Freight Invoice") or doc["doc_nature"] is not None):
        errors.append(f"{gid}: collection / nature mismatch")
    for name, field in {**doc["headers"], **{f"phase2.{k}": v for k, v in doc["phase2"].items()}}.items():
        errors += check_field(f"{gid}/{name}", field, doc["pages"])
        value = field["value"]
        if name in ("PO_NUMBER",) and value is not None:
            if not isinstance(value, list) or not value or len(set(value)) != len(value):
                errors.append(f"{gid}: PO_NUMBER must be a non-empty list of distinct strings")
            elif any(not PO_FORMAT.match(v) for v in value) and "po_format_nonstandard" not in doc["issues"]:
                errors.append(f"{gid}: PO {value} is not ######-## and is not flagged po_format_nonstandard")
        elif value is not None and not isinstance(value, str):
            errors.append(f"{gid}/{name}: value must be text")
        if name in ("DOC_DATE", "phase2.DUE_DATE", "phase2.ORDER_DATE", "phase2.ARRIVAL_DATE") and value is not None:
            try:
                date.fromisoformat(value)
            except ValueError:
                errors.append(f"{gid}/{name}: not an ISO date")
        if name in ("TOTAL_AMOUNT", "AMOUNT_DUE", "DUTIES_ACH_AMOUNT") and value is not None and dec(value) is None:
            errors.append(f"{gid}/{name}: not a decimal")
    vendor = doc["headers"].get("VENDOR_NAME", {}).get("value")
    if vendor and vendor.casefold() in self_names:
        errors.append(f"{gid}: VENDOR_NAME is the deploying organization")
    if any(f["value"] in (None, []) for f in doc["headers"].values()) and not doc["issues"]:
        errors.append(f"{gid}: an unavailable required value needs a review issue")
    if doc["collection"] == "po-receiving" and not doc["po_links"] and not (
            {"missing_required_po", "unknown_type"} & set(doc["issues"])):
        errors.append(f"{gid}: PO-collection document without PO links needs an issue")
    errors += check_rows(gid, doc)
    return errors


def check_rows(gid, doc):
    errors = []
    rows = doc["rows"]
    if doc["expected_row_count"] != len(rows):
        errors.append(f"{gid}: expected_row_count != rows")
    if doc["doc_type"] not in ROW_TYPES or doc["collection"] != "po-receiving":
        if rows:
            errors.append(f"{gid}: rows outside PO/invoice scope")
        return errors
    if not rows and "rows_unavailable" not in doc["issues"]:
        errors.append(f"{gid}: no rows without rows_unavailable issue")
    total = Decimal(0)
    for ordinal, row in enumerate(rows, 1):
        label = f"{gid}/{row['id']}"
        if row["order"] != ordinal:
            errors.append(f"{label}: order is not sequential")
        if not set(row["pages"]) <= set(doc["pages"]):
            errors.append(f"{label}: row outside document pages")
        if set(row["cells"]) != set(CELLS):
            errors.append(f"{label}: incomplete cell contract")
        values = {}
        for name, field in row["cells"].items():
            errors += check_field(f"{label}/{name}", field, row["pages"])
            value = field["value"]
            if name in DECIMAL_CELLS and value is not None:
                if dec(value) is None:
                    errors.append(f"{label}/{name}: not a decimal")
                values[name] = dec(value)
            if name == "received_quantity" and value is not None:
                errors.append(f"{label}: received_quantity must stay unavailable")
        qty = values.get("invoiced_quantity") or values.get("shipped_quantity")
        price, amount = values.get("unit_price"), values.get("line_amount")
        if qty is not None and price is not None and amount is not None:
            expect = qty * price * (100 - (values.get("discount_percent") or 0)) / 100
            if abs(abs(expect.quantize(CENT, ROUND_HALF_UP)) - abs(amount)) > CENT:
                errors.append(f"{label}: line amount {amount} != qty x price x discount {expect:.4f}")
        total += amount or 0
    sub = doc["phase2"].get("SUBTOTAL", {}).get("value")
    if doc["doc_type"] == "Purchase Order":
        # POs print quantity, standard cost and line discount; the subtotal is quantity x net cost.
        net_total = Decimal(0)
        for row in rows:
            c = {k: dec(v["value"]) for k, v in row["cells"].items() if k in DECIMAL_CELLS and v["value"]}
            net = (c["unit_price"] * (100 - (c.get("discount_percent") or 0)) / 100).quantize(Decimal("0.0001"))
            net_total += c["ordered_quantity"] * net
        if sub is not None and "missing_pages" not in doc["issues"] and dec(sub) != net_total.quantize(CENT, ROUND_HALF_UP):
            errors.append(f"{gid}: PO SUBTOTAL {sub} != sum of quantity x net cost {net_total}")
        disc = dec(doc["phase2"].get("DISCOUNT_PCT", {}).get("value") or 0)
        if sub is not None and grand_po(doc) is not None and \
                grand_po(doc) != dec(sub) - (dec(sub) * disc / 100).quantize(CENT, ROUND_HALF_UP):
            errors.append(f"{gid}: PO TOTAL_AMOUNT does not equal SUBTOTAL less header discount")
    elif sub is not None and "missing_pages" not in doc["issues"] and dec(sub) != total:
        errors.append(f"{gid}: SUBTOTAL {sub} != sum of line amounts {total}")
    grand = doc["headers"].get("TOTAL_AMOUNT", {}).get("value")
    if doc["doc_type"] == "Invoice" and grand is not None and sub is not None:
        freight = dec(doc["phase2"].get("FREIGHT_AMOUNT", {}).get("value") or 0)
        foots = dec(grand) == dec(sub) + freight
        if foots == ("arithmetic_discrepancy" in doc["issues"]):
            errors.append(f"{gid}: total/subtotal footing disagrees with the arithmetic_discrepancy flag")
    return errors


def grand_po(doc):
    return dec(doc["headers"]["TOTAL_AMOUNT"]["value"]) if doc["headers"]["TOTAL_AMOUNT"]["value"] else None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("manifest", nargs="?", type=Path, default=HERE / "corpus" / "manifest.json")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    errors = validate(manifest, args.manifest.parent)
    for error in errors:
        print(f"FAIL: {error}")
    if not errors:
        st = manifest["stats"]
        print(f"PASS: {st['sources']} sources, {st['pages']} pages, {st['documents']} documents, {st['rows']} rows")
        print("Synthetic and unreviewed: structural validity is not owner approval.")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
