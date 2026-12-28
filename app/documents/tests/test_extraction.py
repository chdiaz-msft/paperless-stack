import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

import pymupdf
import pytest

from documents.extraction import InvalidPDFError, Page, analyze, extract, propose

FIXTURES = Path(__file__).resolve().parents[3] / "phase1" / "fixtures"


def fixture(name: str) -> list[Page]:
    return analyze((FIXTURES / name).read_bytes())


class ExtractionTests(TestCase):
    def test_authored_manifest_against_source_content(self) -> None:
        for packet in json.loads((FIXTURES / "manifest.json").read_text())["sources"]:
            pages = fixture(packet["path"])
            groups = propose(pages)
            for expected in packet["documents"]:
                with self.subTest(document=expected["id"]):
                    numbers = expected["pages"]
                    if numbers not in groups and any("image_only" in pages[n - 1]["issues"] for n in numbers):
                        assert all([n] in groups for n in numbers)
                        continue
                    assert numbers in groups
                    doc = extract(pages, numbers)
                    assert doc["doc_type"] == (expected["doc_type"] or "")
                    for key, field in expected["headers"].items():
                        value = field["value"]
                        if key == "PO_NUMBER" and value is None:
                            value = []
                        assert doc["headers"].get(key) == value, key
                    assert len(doc["rows"]) == len(expected["rows"])
                    for row, want in zip(doc["rows"], expected["rows"], strict=True):
                        assert row["page"] in want["pages"]
                        for key, cell in want["cells"].items():
                            assert row.get(key.upper()) == cell["value"], key

    def test_mixed_packet_groups_terms_and_preserves_decimal_evidence(self) -> None:
        pages = fixture("supplier-a.pdf")
        groups = propose(pages)
        assert groups == [[1, 2, 3], [4], [5], [6], [7], [8], [9], [10]]
        docs = [extract(pages, group) for group in groups]
        assert [d["doc_type"] for d in docs] == [
            "Purchase Order",
            "Purchase Order",
            "Invoice",
            "Invoice",
            "Bill of Lading",
            "Packing List",
            "Pick List",
            "Overstock Sheet",
        ]
        assert not any(d["issues"] for d in docs)
        assert docs[4]["headers"]["PO_NUMBER"] == ["000123-A", "000124-A"]
        assert docs[4]["evidence"]["BOL_NUMBER"] == 7
        assert docs[5]["headers"]["SHIPMENT_NO"] == "SHIP-A-001"
        order, invoice = docs[0], docs[2]
        assert order["headers"]["TOTAL_AMOUNT"] == "8.48625"
        first, second = order["rows"]
        assert first["ORDERED_QUANTITY"] == "2.5"
        assert first["UNIT_PRICE"] == "1.2345"
        assert first["LINE_AMOUNT"] == "3.08625"
        assert second["DISCOUNT_PERCENT"] == "10"
        assert second["LINE_AMOUNT"] == "5.40000"
        assert second["page"] == 2
        assert invoice["rows"][1]["INVOICED_QUANTITY"] == "3"
        assert invoice["rows"][1]["ORDERED_QUANTITY"] is None

    @patch("documents.extraction._read_scan", new=Mock(return_value=(None, "")))
    def test_alternate_layout_without_ocr_does_not_guess_scanned_rows(self) -> None:
        pages = fixture("supplier-b.pdf")
        assert propose(pages) == [[1], [2], [3], [4]]
        assert "image_only" in pages[2]["issues"]
        invoice = extract(pages, [2, 3])
        assert "image_only" in invoice["issues"]
        assert invoice["headers"]["PO_NUMBER"] == ["00B-007-Z"]
        assert invoice["headers"]["DOC_ID"] == "INV-B-900"
        assert len(invoice["rows"]) == 15
        assert invoice["rows"][-1]["DESCRIPTION"] == "Synthetic item 15"
        assert invoice["rows"][-1]["page"] == 2

    def test_installed_offline_ocr_reads_sideways_invoice_but_keeps_review(self) -> None:
        pages = fixture("supplier-b.pdf")
        if not pages[2]["text"] and "ocr_failed" not in pages[2]["issues"]:
            self.skipTest("Optional English Windows OCR not installed")
        assert propose(pages) == [[1], [2, 3], [4]]
        # Printed portrait, scanned a quarter turn clockwise: shown a quarter turn back.
        assert pages[2]["orientation"] == {"angle": 270, "method": "ocr", "certain": True}
        invoice = extract(pages, [2, 3])
        assert "ocr_continuation_review" in invoice["issues"]
        assert "image_only" in invoice["issues"]
        assert invoice["headers"]["PO_NUMBER"] == ["00B-007-Z"]
        assert invoice["headers"]["DOC_ID"] == "INV-B-900"
        assert len(invoice["rows"]) == 30
        for number, row in enumerate(invoice["rows"][15:], 16):
            assert row["page"] == 3
            assert row["LINE_NUMBER"] == str(number)
            assert row["INTERNAL_PRODUCT_NUMBER"] == f"00{number}-A"
            assert row["VENDOR_ITEM_NUMBER"] == f"V-{number}"
            assert row["LINE_AMOUNT"] == "1.0000"

    def test_misread_item_number_fails_raster_verification(self) -> None:
        text = "Invoice\n" + "\n".join(f"Synthetic item {i}" for i in range(17, 32))
        upright = {"angle": 270, "method": "ocr", "certain": True}
        with patch("documents.extraction._read_scan", return_value=(upright, text)):
            pages = fixture("supplier-b.pdf")
        assert "ocr_unverified" in pages[2]["issues"]
        assert propose(pages) == [[1], [2], [3], [4]]
        assert extract(pages, [3])["rows"] == []

    def test_exceptions_leave_unsupported_values_unset(self) -> None:
        pages = fixture("exceptions.pdf")
        assert propose(pages) == [[i] for i in range(1, 10)]
        docs = [extract(pages, [i]) for i in range(1, 10)]
        for index in (0, 1, 4, 5, 6):
            assert docs[index]["headers"]["PO_NUMBER"] == []
            assert "PO_NUMBER" not in docs[index]["evidence"]
        assert "placeholder_po" in docs[1]["issues"]
        assert docs[2]["headers"]["DOC_DATE"] is None
        assert docs[3]["headers"]["VENDOR_NAME"] is None
        assert docs[4]["doc_type"] == ""
        assert "conflicting_po" in docs[5]["issues"]
        assert "handwriting_unverified" in docs[6]["issues"]
        assert "blank" in docs[7]["issues"]
        assert "ambiguous_boundary" in docs[8]["issues"]

    def test_corrections_recompute_headers_and_row_order(self) -> None:
        pages = fixture("supplier-a.pdf")
        corrected = extract(pages, [2, 1], forced_type="Invoice")
        assert corrected["doc_type"] == "Invoice"
        assert corrected["headers"]["DOC_ID"] is None
        assert corrected["evidence"]["PO_NUMBER"] == 2
        assert [r["INVOICED_QUANTITY"] for r in corrected["rows"]] == ["3", "2.5"]
        packing = extract(pages, [5], forced_type="Packing List")
        assert "DOC_ID" not in packing["headers"]
        assert not packing["rows"]
        merged = extract(pages, [1, 4])
        assert merged["headers"]["PO_NUMBER"] == []
        assert "conflicting_po" in merged["issues"]
        assert "TOTAL_AMOUNT" not in merged["evidence"]

    def test_repeated_invoice_heading_uses_id_and_flags_uncertain_cells(self) -> None:
        pages = fixture("supplier-a.pdf")
        invoice = pages[4]
        damaged = invoice["text"].replace("1.2345", "1.2?45")
        packet: list[Page] = [pages[7], invoice, {"text": damaged, "issues": []}, pages[5]]
        assert propose(packet) == [[1], [2, 3], [4]]
        result = extract(packet, [2, 3])
        assert "uncertain_row" in result["issues"]
        assert result["rows"][2]["page"] == 3
        assert result["rows"][2]["UNIT_PRICE"] is None

    def test_unusable_pdfs_fail_explicitly(self) -> None:
        with pytest.raises(InvalidPDFError, match="Unreadable PDF"):
            analyze(b"not a PDF")
        with pymupdf.open() as pdf:
            pdf.new_page()
            encrypted = pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="test")
        with pytest.raises(ValueError, match="Encrypted"):
            analyze(encrypted)

    def test_large_stacks_have_no_page_limit(self) -> None:
        with pymupdf.open() as pdf:
            for _ in range(201):
                pdf.new_page()
            seen: list[tuple[int, int]] = []
            pages = analyze(pdf.tobytes(), on_page=lambda done, total: seen.append((done, total)))
        assert len(pages) == 201
        assert seen[-1] == (201, 201)
