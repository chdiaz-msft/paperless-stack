from pathlib import Path
from unittest import TestCase

import pymupdf

from documents.extraction import analyze, extract
from documents.regions import locate

FIXTURES = Path(__file__).resolve().parents[3] / "phase1" / "fixtures"


def snapshot(pages, numbers, **evidence):
    doc = extract(pages, numbers)
    return {"pages": numbers, "headers": doc["headers"], "evidence": {**doc["evidence"], **evidence},
            "po_links": [], "rows": [dict(row, id=str(i)) for i, row in enumerate(doc["rows"])]}


class RegionTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = (FIXTURES / "supplier-a.pdf").read_bytes()
        cls.pages = analyze(cls.data)
        cls.pdf = pymupdf.open(stream=cls.data, filetype="pdf")

    @classmethod
    def tearDownClass(cls):
        cls.pdf.close()

    def text(self, page, rect):
        return self.pdf[page - 1].get_textbox(pymupdf.Rect(rect)).strip()

    def test_every_located_value_reads_back_from_its_rectangle(self):
        for numbers in ([1, 2, 3], [4], [5], [7]):
            current = snapshot(self.pages, numbers)
            regions = locate(self.data, self.pages, current)
            with self.subTest(pages=numbers):
                self.assertIn("PO_NUMBER", regions["headers"])
                for key, found in regions["headers"].items():
                    for value, region in found.items():
                        self.assertEqual(self.text(region["page"], region["rect"]), value, key)
                for row in current["rows"]:
                    region = regions["rows"][row["id"]]
                    self.assertEqual(region["page"], row["page"])
                    for key, rect in region["cells"].items():
                        self.assertEqual(self.text(row["page"], rect), row[key], key)
                        if key != "CURRENCY":  # Printed once above the table.
                            self.assertTrue(pymupdf.Rect(region["rect"]).contains(pymupdf.Rect(rect)), key)

    def test_labelled_line_wins_over_repeated_text(self):
        # Page 3 repeats the PO in its terms text.
        po = locate(self.data, self.pages, snapshot(self.pages, [1, 2, 3], PO_NUMBER=3))
        region = po["headers"]["PO_NUMBER"]["000123-A"]
        self.assertEqual(region["page"], 3)
        self.assertAlmostEqual(self.pdf[2].search_for("PO_NUMBER: 000123-A")[0].y0, region["rect"][1], places=1)
        # Page 4's total equals its unit price and line amount.
        current = snapshot(self.pages, [4])
        regions = locate(self.data, self.pages, current)
        total = regions["headers"]["TOTAL_AMOUNT"]["12.5000"]["rect"]
        self.assertLess(total[3], regions["rows"]["0"]["rect"][1])

    def test_unlocatable_values_have_no_region(self):
        current = snapshot(self.pages, [4])
        current["headers"]["DOC_ID"] = "NOT-PRINTED"
        current["evidence"]["DOC_ID"] = 4
        current["rows"][0]["INTERNAL_PRODUCT_NUMBER"] = "edited"
        regions = locate(self.data, self.pages, current)
        self.assertNotIn("DOC_ID", regions["headers"])
        self.assertEqual(regions["rows"], {})

    def test_normalised_value_highlights_its_only_labelled_line(self):
        current = snapshot(self.pages, [4])
        current["headers"]["VENDOR_NAME"] = "Canonical Vendor"
        region = locate(self.data, self.pages, current)["headers"]["VENDOR_NAME"]["Canonical Vendor"]
        self.assertEqual(self.text(4, region["rect"]), "Synthetic Supplier A")

    def test_sources_analysed_before_methods_were_recorded(self):
        current = snapshot(self.pages, [4])
        legacy = [{key: value for key, value in page.items() if key != "method"} for page in self.pages]
        self.assertEqual(locate(self.data, legacy, current), locate(self.data, self.pages, current))
        self.assertIn("PO_NUMBER", locate(self.data, legacy, current)["headers"])

    def test_unreadable_sources_never_raise(self):
        current = snapshot(self.pages, [4])
        ocr = [dict(page, method="offline_ocr") for page in self.pages]
        self.assertEqual(locate(self.data, ocr, current), {"headers": {}, "rows": {}})
        self.assertEqual(locate(b"not a pdf", self.pages, current), {"headers": {}, "rows": {}})
