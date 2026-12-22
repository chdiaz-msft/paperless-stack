"""Build deterministic public PDFs, not independently reviewed business evidence."""

from decimal import Decimal
import hashlib
import json

import fitz

from fixture_manifest import CELLS, COMMON, ROOT, TYPES


def field(value, page, anchor):
    return {
        "value": value, "pages": [page] if value is not None else [],
        "anchor": anchor if value is not None else None, "confidence": None,
        "unavailable_reason": None if value is not None else "not present in synthetic source",
    }


def row(number, page, quantity="1", price="1.0000", *, invoice=False, discount=None):
    amount = Decimal(quantity) * Decimal(price)
    if discount:
        amount *= (Decimal(100) - Decimal(discount)) / Decimal(100)
    values = {
        "line_number": str(number), "internal_product_number": f"00{number}-A",
        "vendor_item_number": f"V-{number}", "description": f"Synthetic item {number}",
        "invoiced_quantity" if invoice else "ordered_quantity": quantity,
        "uom": "EA", "unit_price": price, "line_amount": str(amount),
        "currency": "USD", "discount_percent": discount,
    }
    return {
        "id": f"r{number}", "order": number, "pages": [page],
        "cells": {name: field(values.get(name), page, f"row {number} {name}") for name in sorted(CELLS)},
    }


def document(key, kind, pages, po, vendor="Synthetic Supplier A", *, rows=None, extra=None, issues=None):
    values = {
        "PO_NUMBER": po, "DOC_TYPE": kind, "VENDOR_NAME": vendor, "DOC_DATE": "2026-01-15",
    }
    values.update(extra or {})
    return {
        "id": key, "doc_type": kind, "pages": pages,
        "headers": {name: field(values.get(name), pages[0], name) for name in COMMON + TYPES.get(kind, [])},
        "rows": rows or [], "expected_row_count": len(rows or []), "issues": issues or [],
    }


def definitions():
    a = [
        document("a-po-1", "Purchase Order", [1, 2, 3], ["000123-A"],
                 rows=[row(1, 1, "2.5", "1.2345"), row(2, 2, "3", "2.0000", discount="10")],
                 extra={"TOTAL_AMOUNT": "8.48625"}),
        document("a-po-2", "Purchase Order", [4], ["000124-A"],
                 rows=[row(1, 4, "1", "12.5000")], extra={"TOTAL_AMOUNT": "12.5000"}),
        document("a-invoice-1", "Invoice", [5], ["000123-A"],
                 rows=[row(1, 5, "2.5", "1.2345", invoice=True), row(2, 5, "3", "2.0000", invoice=True, discount="10")],
                 extra={"DOC_ID": "INV-A-001", "TOTAL_AMOUNT": "8.48625"}),
        document("a-invoice-2", "Invoice", [6], ["000124-A"],
                 rows=[row(1, 6, "1", "12.5000", invoice=True)],
                 extra={"DOC_ID": "INV-A-002", "TOTAL_AMOUNT": "12.5000"}),
        document("a-shared-bol", "Bill of Lading", [7], ["000123-A", "000124-A"],
                 extra={"BOL_NUMBER": "BOL-A-001"}),
        document("a-packing", "Packing List", [8], ["000123-A"], extra={"SHIPMENT_NO": "SHIP-A-001"}),
        document("a-pick", "Pick List", [9], ["000123-A"]),
        document("a-overstock", "Overstock Sheet", [10], ["000124-A"]),
    ]
    b_rows = [row(n, 2 if n <= 15 else 3, invoice=True) for n in range(1, 31)]
    b = [
        document("b-po", "Purchase Order", [1], ["00B-007-Z"], "Synthetic Supplier B",
                 rows=[row(1, 1, "30", "1.0000")], extra={"TOTAL_AMOUNT": "30.0000"}),
        document("b-invoice", "Invoice", [2, 3], ["00B-007-Z"], "Synthetic Supplier B",
                 rows=b_rows, extra={"DOC_ID": "INV-B-900", "TOTAL_AMOUNT": "30.0000"}),
        document("b-packing", "Packing List", [4], ["00B-007-Z"], "Synthetic Supplier B",
                 extra={"SHIPMENT_NO": "SHIP-B-800"}),
    ]
    exceptions = [
        document("missing-po", "Pick List", [1], None, issues=["missing_required_po"]),
        document("in-body", "Pick List", [2], None, issues=["placeholder_po"]),
        document("missing-date", "Packing List", [3], ["000123-A"],
                 extra={"DOC_DATE": None, "SHIPMENT_NO": "SHIP-X-1"}, issues=["missing_required_date"]),
        document("self-vendor", "Pick List", [4], ["000123-A"],
                 extra={"VENDOR_NAME": None}, issues=["self_organization_not_vendor"]),
        document("unknown", None, [5], None, extra={"VENDOR_NAME": None, "DOC_DATE": None},
                 issues=["unknown_type", "missing_required_po"]),
        document("conflicting", "Invoice", [6], None, rows=[row(1, 6, invoice=True)],
                 extra={"DOC_ID": "INV-X-1", "TOTAL_AMOUNT": "2.00"},
                 issues=["conflicting_po", "arithmetic_discrepancy"]),
        document("uncertain-mark", "Pick List", [7], None, issues=["handwriting_unverified"]),
    ]
    return [
        ("supplier-a", 10, a, {}, {}),
        ("supplier-b", 4, b, {3: 90}, {}),
        ("exceptions", 9, exceptions, {}, {8: "blank", 9: "review"}),
        ("pick-original", 1, [document("pick-original", "Pick List", [1], ["000123-A"])], {}, {}),
        ("pick-annotated", 1, [document("pick-annotated", "Pick List", [1], ["000123-A"])], {}, {}),
    ]


def render(source_id, count, documents, rotations, dispositions, target):
    pdf = fitz.open()
    for page_number in range(1, count + 1):
        page = pdf.new_page(width=612, height=792)
        if dispositions.get(page_number) == "blank":
            continue
        lines = ["SYNTHETIC REGRESSION ONLY - NOT A CLIENT ORIGINAL", f"{source_id}: source page {page_number}"]
        group = next((d for d in documents if page_number in d["pages"]), None)
        if group:
            heading = group["doc_type"] or "Unrecognized document"
            if group["id"] == "a-packing":
                heading = "Packing Slip"
            lines.append(heading)
            for name, record in group["headers"].items():
                value = record["value"]
                if value is not None and name != "DOC_TYPE":
                    label = "Customer PO" if source_id == "supplier-b" and name == "PO_NUMBER" else name
                    lines.append(f"{label}: {', '.join(value) if isinstance(value, list) else value}")
            if source_id == "supplier-b":
                lines.extend(["Supplier order: SALES-9999", "Delivery identifier: DELIVERY-8888"])
            if group["id"] == "a-po-1" and page_number == 3:
                lines.append("Terms and conditions: continuation of PO 000123-A. No additional items.")
            page_rows = [r for r in group["rows"] if page_number in r["pages"]]
            if page_rows:
                lines.append("Currency: USD (rows and total)")
                lines.append("Line | Product | Vendor item | Quantity | UOM | Unit price | Discount % | Amount")
                for record in page_rows:
                    cells = {k: v["value"] for k, v in record["cells"].items()}
                    qty = cells["ordered_quantity"] or cells["invoiced_quantity"]
                    lines.append(" | ".join(str(value or "-") for value in (
                        cells["line_number"], cells["internal_product_number"],
                        cells["vendor_item_number"], qty, cells["uom"], cells["unit_price"],
                        cells["discount_percent"], cells["line_amount"],
                    )))
                    lines.append(cells["description"])
                lines.append("Subtotal shown for reference; not an item row.")
            extra_text = {
                "in-body": "PO_NUMBER: IN BODY",
                "self-vendor": "Bill to: Synthetic Deploying Organization; supplier not stated.",
                "conflicting": "Customer PO: 000123-A / 000124-A (conflicting labels, unresolved)",
                "uncertain-mark": "Simulated annotation: PO ?0?123-A (not genuine handwriting)",
            }
            if group["id"] in extra_text:
                lines.append(extra_text[group["id"]])
        else:
            lines.append("Ambiguous boundary placeholder: no confirmed business document.")
        if source_id == "pick-annotated":
            lines.append("Synthetic annotation: circle beside quantity; NOT evidence of receipt.")
            page.draw_circle((520, 220), 18, color=(0.8, 0, 0), width=2)
        y = 30
        for text in lines:
            page.insert_text((24, y), text, fontsize=9, fontname="helv")
            y += 13
        page.set_rotation(rotations.get(page_number, 0))
    if source_id == "supplier-b":
        scanned = fitz.open()
        for index in range(len(pdf)):
            if index == 2:
                original = pdf[index]
                pixels = original.get_pixmap(matrix=fitz.Matrix(1.2, 1.2))
                page = scanned.new_page(width=original.rect.width, height=original.rect.height)
                page.insert_image(page.rect, stream=pixels.tobytes("png"))
            else:
                scanned.insert_pdf(pdf, from_page=index, to_page=index)
        pdf.close()
        pdf = scanned
    pdf.set_metadata({"title": f"Synthetic {source_id}", "author": "POC regression fixture generator"})
    target.write_bytes(pdf.tobytes(no_new_id=True, deflate=True))
    pdf.close()


def main():
    directory = ROOT / "fixtures"
    directory.mkdir(exist_ok=True)
    manifest = {"schema_version": "1", "sources": [], "coverage": []}
    for sid, count, documents, rotations, dispositions in definitions():
        target = directory / f"{sid}.pdf"
        render(sid, count, documents, rotations, dispositions, target)
        manifest["sources"].append({
            "id": sid, "path": target.name,
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "page_count": count, "provenance": "synthetic",
            "approval": {"status": "unreviewed", "reviewer": None, "evidence_ref": None},
            "page_dispositions": [
                {"page": p, "disposition": dispositions.get(p, "document"),
                 "reason": "Authored synthetic mapping; no independent original review"}
                for p in range(1, count + 1)
            ], "documents": documents,
        })
    cases = [
        ("Source integrity", ["supplier-a", "supplier-b"], "synthetic-only", "Compare original SHA-256 and all dispositions."),
        ("Separation", ["supplier-a"], "synthetic-only", "10 pages, 8 groups; PO continuation and terms remain together."),
        ("Grouping correction", ["supplier-a", "exceptions"], "blocked", "Future split/merge/reorder integration; page 9 remains review."),
        ("Six-type coverage", ["supplier-a"], "synthetic-only", "All six types; Overstock is entirely synthetic."),
        ("Required fields", ["exceptions"], "synthetic-only", "Missing/placeholder/date/self/unknown/conflicting PO; real handwriting still missing."),
        ("Label discrimination", ["supplier-b"], "synthetic-only", "Customer PO 00B-007-Z differs from SALES-9999 and DELIVERY-8888."),
        ("Row completeness", ["supplier-a", "supplier-b"], "synthetic-only", "All 38 authored PO/invoice rows; B invoice spans rotated repeated-header page."),
        ("Row editing", ["supplier-b"], "blocked", "Future API/browser add/change/delete/split/merge with audit."),
        ("Reruns and concurrency", ["supplier-a"], "blocked", "Future type rerun, competing revision, ambiguous row comparison."),
        ("Multi-PO retrieval", ["supplier-a"], "synthetic-only", "One page 7 BOL maps to 000123-A and 000124-A."),
        ("Search precision", ["supplier-a", "supplier-b"], "blocked", "Future queries: 000123-A versus 000123, 000123-B, 123-A; partial explicit."),
        ("Search completeness", ["supplier-b"], "blocked", "30 rows are not 30 documents; >25 authorized document corpus still needed."),
        ("Duplicate/version handling", ["pick-original", "pick-annotated"], "synthetic-only", "Reupload same bytes; annotation variants have distinct hashes."),
        ("Recovery", [], "blocked", "Future real timeout/malformed/truncated/model/repository/worker/sync failures."),
        ("Permissions", [], "blocked", "Need approved operator/viewer and restricted document identities."),
        ("Export and restore", ["supplier-a"], "blocked", "Future isolated export/restore; include formula-leading text case."),
        ("End-to-end use", ["supplier-a", "supplier-b"], "blocked", "Future fresh isolated UI batch; no application exists."),
    ]
    manifest["coverage"] = [
        {"gate": gate, "sources": sources, "status": status, "scenario": scenario}
        for gate, sources, status, scenario in cases
    ]
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("Built 5 synthetic PDFs, 25 pages, 20 logical groups; owner review remains blocked.")


if __name__ == "__main__":
    main()
