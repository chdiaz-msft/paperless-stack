import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import pymupdf

from documents.extraction import analyze, extract, propose


FIXTURES = Path(__file__).resolve().parents[3] / "phase1" / "fixtures"


def fixture(name):
    return analyze((FIXTURES / name).read_bytes())


class ExtractionTests(TestCase):
    def test_authored_manifest_against_source_content(self):
        for packet in json.loads((FIXTURES / "manifest.json").read_text())["sources"]:
            pages = fixture(packet["path"])
            groups = propose(pages)
            for expected in packet["documents"]:
                with self.subTest(document=expected["id"]):
                    numbers = expected["pages"]
                    if numbers not in groups and any("image_only" in pages[n-1]["issues"] for n in numbers):
                        self.assertTrue(all([n] in groups for n in numbers))
                        continue
                    self.assertIn(numbers, groups)
                    doc = extract(pages, numbers)
                    self.assertEqual(doc["doc_type"], expected["doc_type"] or "")
                    for key, field in expected["headers"].items():
                        value = field["value"]
                        if key == "PO_NUMBER" and value is None:
                            value = []
                        self.assertEqual(doc["headers"].get(key), value, key)
                    self.assertEqual(len(doc["rows"]), len(expected["rows"]))
                    for row, want in zip(doc["rows"], expected["rows"]):
                        self.assertIn(row["page"], want["pages"])
                        for key, cell in want["cells"].items():
                            self.assertEqual(row.get(key.upper()), cell["value"], key)

    def test_mixed_packet_groups_terms_and_preserves_decimal_evidence(self):
        pages = fixture("supplier-a.pdf")
        groups = propose(pages)
        self.assertEqual(groups, [[1, 2, 3], [4], [5], [6], [7], [8], [9], [10]])
        docs = [extract(pages, group) for group in groups]
        self.assertEqual([d["doc_type"] for d in docs], [
            "Purchase Order", "Purchase Order", "Invoice", "Invoice",
            "Bill of Lading", "Packing List", "Pick List", "Overstock Sheet",
        ])
        self.assertFalse(any(d["issues"] for d in docs))
        self.assertEqual(docs[4]["headers"]["PO_NUMBER"], ["000123-A", "000124-A"])
        self.assertEqual(docs[4]["evidence"]["BOL_NUMBER"], 7)
        self.assertEqual(docs[5]["headers"]["SHIPMENT_NO"], "SHIP-A-001")
        order, invoice = docs[0], docs[2]
        self.assertEqual(order["headers"]["TOTAL_AMOUNT"], "8.48625")
        first, second = order["rows"]
        self.assertEqual(first["ORDERED_QUANTITY"], "2.5")
        self.assertEqual(first["UNIT_PRICE"], "1.2345")
        self.assertEqual(first["LINE_AMOUNT"], "3.08625")
        self.assertEqual(second["DISCOUNT_PERCENT"], "10")
        self.assertEqual(second["LINE_AMOUNT"], "5.40000")
        self.assertEqual(second["page"], 2)
        self.assertEqual(invoice["rows"][1]["INVOICED_QUANTITY"], "3")
        self.assertIsNone(invoice["rows"][1]["ORDERED_QUANTITY"])

    @patch("documents.extraction._read_scan", return_value=(None, ""))
    def test_alternate_layout_without_ocr_does_not_guess_scanned_rows(self, _ocr):
        pages = fixture("supplier-b.pdf")
        self.assertEqual(propose(pages), [[1], [2], [3], [4]])
        self.assertIn("image_only", pages[2]["issues"])
        invoice = extract(pages, [2, 3])
        self.assertIn("image_only", invoice["issues"])
        self.assertEqual(invoice["headers"]["PO_NUMBER"], ["00B-007-Z"])
        self.assertEqual(invoice["headers"]["DOC_ID"], "INV-B-900")
        self.assertEqual(len(invoice["rows"]), 15)
        self.assertEqual(invoice["rows"][-1]["DESCRIPTION"], "Synthetic item 15")
        self.assertEqual(invoice["rows"][-1]["page"], 2)

    def test_installed_offline_ocr_reads_sideways_invoice_but_keeps_review(self):
        pages = fixture("supplier-b.pdf")
        if not pages[2]["text"] and "ocr_failed" not in pages[2]["issues"]:
            self.skipTest("Optional English Windows OCR not installed")
        self.assertEqual(propose(pages), [[1], [2, 3], [4]])
        # Printed portrait, scanned a quarter turn clockwise: shown a quarter turn back.
        self.assertEqual(pages[2]["orientation"], {"angle": 270, "method": "ocr", "certain": True})
        invoice = extract(pages, [2, 3])
        self.assertIn("ocr_continuation_review", invoice["issues"])
        self.assertIn("image_only", invoice["issues"])
        self.assertEqual(invoice["headers"]["PO_NUMBER"], ["00B-007-Z"])
        self.assertEqual(invoice["headers"]["DOC_ID"], "INV-B-900")
        self.assertEqual(len(invoice["rows"]), 30)
        for number, row in enumerate(invoice["rows"][15:], 16):
            self.assertEqual(row["page"], 3)
            self.assertEqual(row["LINE_NUMBER"], str(number))
            self.assertEqual(row["INTERNAL_PRODUCT_NUMBER"], f"00{number}-A")
            self.assertEqual(row["VENDOR_ITEM_NUMBER"], f"V-{number}")
            self.assertEqual(row["LINE_AMOUNT"], "1.0000")

    def test_misread_item_number_fails_raster_verification(self):
        text = "Invoice\n" + "\n".join(f"Synthetic item {i}" for i in range(17, 32))
        upright = {"angle": 270, "method": "ocr", "certain": True}
        with patch("documents.extraction._read_scan", return_value=(upright, text)):
            pages = fixture("supplier-b.pdf")
        self.assertIn("ocr_unverified", pages[2]["issues"])
        self.assertEqual(propose(pages), [[1], [2], [3], [4]])
        self.assertEqual(extract(pages, [3])["rows"], [])

    def test_exceptions_leave_unsupported_values_unset(self):
        pages = fixture("exceptions.pdf")
        self.assertEqual(propose(pages), [[i] for i in range(1, 10)])
        docs = [extract(pages, [i]) for i in range(1, 10)]
        for index in (0, 1, 4, 5, 6):
            self.assertEqual(docs[index]["headers"]["PO_NUMBER"], [])
            self.assertNotIn("PO_NUMBER", docs[index]["evidence"])
        self.assertIn("placeholder_po", docs[1]["issues"])
        self.assertIsNone(docs[2]["headers"]["DOC_DATE"])
        self.assertIsNone(docs[3]["headers"]["VENDOR_NAME"])
        self.assertEqual(docs[4]["doc_type"], "")
        self.assertIn("conflicting_po", docs[5]["issues"])
        self.assertIn("handwriting_unverified", docs[6]["issues"])
        self.assertIn("blank", docs[7]["issues"])
        self.assertIn("ambiguous_boundary", docs[8]["issues"])

    def test_corrections_recompute_headers_and_row_order(self):
        pages = fixture("supplier-a.pdf")
        corrected = extract(pages, [2, 1], forced_type="Invoice")
        self.assertEqual(corrected["doc_type"], "Invoice")
        self.assertIsNone(corrected["headers"]["DOC_ID"])
        self.assertEqual(corrected["evidence"]["PO_NUMBER"], 2)
        self.assertEqual([r["INVOICED_QUANTITY"] for r in corrected["rows"]], ["3", "2.5"])
        packing = extract(pages, [5], forced_type="Packing List")
        self.assertNotIn("DOC_ID", packing["headers"])
        self.assertFalse(packing["rows"])
        merged = extract(pages, [1, 4])
        self.assertEqual(merged["headers"]["PO_NUMBER"], [])
        self.assertIn("conflicting_po", merged["issues"])
        self.assertNotIn("TOTAL_AMOUNT", merged["evidence"])

    def test_repeated_invoice_heading_uses_id_and_flags_uncertain_cells(self):
        pages = fixture("supplier-a.pdf")
        invoice = pages[4]
        damaged = invoice["text"].replace("1.2345", "1.2?45")
        packet = [pages[7], invoice, {"text": damaged, "issues": []}, pages[5]]
        self.assertEqual(propose(packet), [[1], [2, 3], [4]])
        result = extract(packet, [2, 3])
        self.assertIn("uncertain_row", result["issues"])
        self.assertEqual(result["rows"][2]["page"], 3)
        self.assertIsNone(result["rows"][2]["UNIT_PRICE"])

    def test_unusable_pdfs_fail_explicitly(self):
        with self.assertRaises(ValueError):
            analyze(b"not a PDF")
        with pymupdf.open() as pdf:
            pdf.new_page()
            encrypted = pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="test")
        with self.assertRaisesRegex(ValueError, "Encrypted"):
            analyze(encrypted)

    def test_page_limit_checked_before_analysis(self):
        with pymupdf.open() as pdf:
            for _ in range(201):
                pdf.new_page()
            with self.assertRaisesRegex(ValueError, "200"):
                analyze(pdf.tobytes())
