"""Validate Phase 1 evidence; synthetic fixtures never confer owner approval."""

import argparse
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
TYPES = {
    "Purchase Order": ["TOTAL_AMOUNT"],
    "Invoice": ["DOC_ID", "TOTAL_AMOUNT"],
    "Packing List": ["SHIPMENT_NO"],
    "Bill of Lading": ["BOL_NUMBER"],
    "Pick List": [],
    "Overstock Sheet": [],
}
COMMON = ["PO_NUMBER", "DOC_TYPE", "VENDOR_NAME", "DOC_DATE"]
DECIMALS = {
    "ordered_quantity", "picked_quantity", "shipped_quantity",
    "backordered_quantity", "invoiced_quantity", "received_quantity",
    "unit_price", "discount_percent", "discount_amount", "line_amount", "line_weight",
}
CELLS = DECIMALS | {
    "line_number", "internal_product_number", "vendor_item_number",
    "description", "uom", "bin_location", "currency",
}
GATES = {
    "Source integrity", "Separation", "Grouping correction", "Six-type coverage",
    "Required fields", "Label discrimination", "Row completeness", "Row editing",
    "Reruns and concurrency", "Multi-PO retrieval", "Search precision",
    "Search completeness", "Duplicate/version handling", "Recovery", "Permissions",
    "Export and restore", "End-to-end use",
}


def validate(manifest, base, require_approved=False):
    schema = json.loads((ROOT / "manifest.schema.json").read_text(encoding="utf-8"))
    errors = [
        f"{'.'.join(map(str, error.absolute_path))}: {error.message}"
        for error in Draft202012Validator(schema).iter_errors(manifest)
    ]
    if errors:
        return errors
    seen = set()
    for source in manifest["sources"]:
        sid = source["id"]
        if sid in seen:
            errors.append(f"{sid}: duplicate source ID")
        seen.add(sid)
        path = (base / source["path"]).resolve()
        if not path.is_relative_to(base.resolve()):
            errors.append(f"{sid}: source must remain inside manifest directory")
            continue
        try:
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != source["sha256"]:
                errors.append(f"{sid}: SHA-256 mismatch")
            reader = PdfReader(path)
            if reader.is_encrypted or len(reader.pages) != source["page_count"]:
                errors.append(f"{sid}: encrypted or wrong page count")
        except Exception as exc:
            errors.append(f"{sid}: unreadable source ({type(exc).__name__})")
        coverage = Counter()
        for disposition in source["page_dispositions"]:
            coverage[disposition["page"]] += 1
        if coverage != Counter(range(1, source["page_count"] + 1)):
            errors.append(f"{sid}: page dispositions must cover every page exactly once")
        mapped = Counter()
        group_ids = set()
        for group in source["documents"]:
            gid = group["id"]
            if gid in group_ids:
                errors.append(f"{sid}: duplicate logical document ID")
            group_ids.add(gid)
            mapped.update(group["pages"])
            kind = group["doc_type"]
            required = COMMON + TYPES.get(kind, [])
            if set(group["headers"]) != set(required):
                errors.append(f"{sid}/{gid}: incorrect required header set")
            if group["headers"].get("DOC_TYPE", {}).get("value") != kind:
                errors.append(f"{sid}/{gid}: type/header mismatch")
            if any(field["value"] is None or field["value"] == [] for field in group["headers"].values()) and not group["issues"]:
                errors.append(f"{sid}/{gid}: unavailable required value requires review issue")
            for name, field in group["headers"].items():
                value = field["value"]
                if name == "PO_NUMBER" and value is not None:
                    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
                        errors.append(f"{gid}: PO_NUMBER must be a text list or unavailable")
                    elif len(set(value)) != len(value):
                        errors.append(f"{gid}: duplicate PO reference")
                elif value is not None and not isinstance(value, str):
                    errors.append(f"{gid}/{name}: value must be text")
                check_evidence(field, group["pages"], f"{gid}/{name}", errors)
                if name == "TOTAL_AMOUNT":
                    check_decimal(value, f"{gid}/{name}", errors)
                if name == "DOC_DATE" and value is not None:
                    try:
                        if date.fromisoformat(value).isoformat() != value:
                            raise ValueError
                    except (TypeError, ValueError):
                        errors.append(f"{gid}: document date must be ISO calendar date")
            rows = group["rows"]
            if kind in ("Purchase Order", "Invoice"):
                if group["expected_row_count"] != len(rows):
                    errors.append(f"{gid}: incomplete expected row set")
                if not rows and "rows_unavailable" not in group["issues"]:
                    errors.append(f"{gid}: no rows without explicit unavailable issue")
            elif rows or group["expected_row_count"] != 0:
                errors.append(f"{gid}: rows outside PO/invoice scope")
            row_ids = set()
            for ordinal, row in enumerate(rows, 1):
                if row["id"] in row_ids or row["order"] != ordinal:
                    errors.append(f"{gid}: duplicate row ID or invalid order")
                row_ids.add(row["id"])
                if not set(row["pages"]).issubset(group["pages"]):
                    errors.append(f"{gid}: row evidence outside group")
                if set(row["cells"]) != CELLS:
                    errors.append(f"{gid}/{row['id']}: incomplete cell contract")
                for name, field in row["cells"].items():
                    value = field["value"]
                    check_evidence(field, row["pages"], f"{gid}/{row['id']}/{name}", errors)
                    if name in DECIMALS:
                        check_decimal(value, f"{gid}/{row['id']}/{name}", errors)
                    elif value is not None and not isinstance(value, str):
                        errors.append(f"{gid}/{name}: cell must be text or null")
                    if name == "received_quantity" and value is not None:
                        errors.append(f"{gid}: synthetic POC has no confirmed receiving evidence")
        accountable = {p["page"] for p in source["page_dispositions"] if p["disposition"] == "document"}
        if mapped != Counter(accountable):
            errors.append(f"{sid}: groups omit or duplicate document pages")
        approval = source["approval"]
        if require_approved and approval["status"] != "owner-reviewed":
            errors.append(f"{sid}: independent owner source review required")
        if approval["status"] == "owner-reviewed" and (
            not approval["reviewer"] or not approval["evidence_ref"]
        ):
            errors.append(f"{sid}: owner review requires named reviewer and protected evidence reference")
    coverage = manifest["coverage"]
    if Counter(item["gate"] for item in coverage) != Counter(GATES):
        errors.append("coverage: every section 9 gate must appear exactly once")
    for item in coverage:
        if not set(item["sources"]).issubset(seen):
            errors.append(f"coverage/{item['gate']}: unknown source reference")
        if require_approved and item["status"] != "owner-reviewed":
            errors.append(f"coverage/{item['gate']}: approved evidence missing")
    return errors


def check_evidence(field, pages, label, errors):
    if not set(field["pages"]).issubset(pages):
        errors.append(f"{label}: evidence outside source pages")
    if field["value"] is None and not field["unavailable_reason"]:
        errors.append(f"{label}: null requires unavailable reason")
    if field["value"] is not None and (not field["pages"] or not field["anchor"]):
        errors.append(f"{label}: value requires page and label evidence")
    if field["value"] is not None and field["unavailable_reason"] is not None:
        errors.append(f"{label}: available value cannot have unavailable reason")


def check_decimal(value, label, errors):
    if value is None:
        return
    try:
        if not isinstance(value, str) or not Decimal(value).is_finite():
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        errors.append(f"{label}: finite decimal string required")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--require-approved", action="store_true")
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        errors = validate(manifest, args.manifest.parent, args.require_approved)
    except (OSError, ValueError) as exc:
        print(f"FAIL: {type(exc).__name__}")
        return 1
    for error in errors:
        print(f"FAIL: {error}")
    if not errors:
        print("PASS: structure, source hashes, PDF pages, evidence and row coverage")
        print("Owner approval is not implied by structural validation.")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
