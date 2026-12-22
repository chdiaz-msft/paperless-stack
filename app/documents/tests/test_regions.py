from pathlib import Path
from unittest import TestCase, skipUnless

import pymupdf

from documents.extraction import analyze, extract
from documents.regions import locate

FIXTURES = Path(__file__).resolve().parents[3] / "phase1" / "fixtures"


def snapshot(pages, numbers, **evidence):
    doc = extract(pages, numbers)
    return {
        "pages": numbers,
        "headers": doc["headers"],
        "evidence": {**doc["evidence"], **evidence},
        "po_links": [],
        "rows": [dict(row, id=str(i)) for i, row in enumerate(doc["rows"])],
    }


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
                        self.assertEqual(len(region["rects"]), 1, key)
                        self.assertEqual(self.text(region["page"], region["rects"][0]), value, key)
                for row in current["rows"]:
                    region = regions["rows"][row["id"]]
                    self.assertEqual(region["page"], row["page"])
                    for key, [rect] in region["cells"].items():
                        self.assertEqual(self.text(row["page"], rect), row[key], key)
                        if key != "CURRENCY":  # Printed once above the table.
                            self.assertTrue(pymupdf.Rect(region["rects"][0]).contains(pymupdf.Rect(rect)), key)

    def test_labelled_line_wins_over_repeated_text(self):
        # Page 3 repeats the PO in its terms text.
        po = locate(self.data, self.pages, snapshot(self.pages, [1, 2, 3], PO_NUMBER=3))
        region = po["headers"]["PO_NUMBER"]["000123-A"]
        self.assertEqual(region["page"], 3)
        self.assertAlmostEqual(self.pdf[2].search_for("PO_NUMBER: 000123-A")[0].y0, region["rects"][0][1], places=1)
        # Page 4's total equals its unit price and line amount.
        current = snapshot(self.pages, [4])
        regions = locate(self.data, self.pages, current)
        [total] = regions["headers"]["TOTAL_AMOUNT"]["12.5000"]["rects"]
        self.assertLess(total[3], regions["rows"]["0"]["rects"][0][1])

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
        self.assertEqual(self.text(4, region["rects"][0]), "Synthetic Supplier A")

    def test_sources_analysed_before_methods_were_recorded(self):
        current = snapshot(self.pages, [4])
        legacy = [{key: value for key, value in page.items() if key != "method"} for page in self.pages]
        self.assertEqual(locate(self.data, legacy, current), locate(self.data, self.pages, current))
        self.assertIn("PO_NUMBER", locate(self.data, legacy, current)["headers"])

    def test_unreadable_sources_never_raise(self):
        current = snapshot(self.pages, [4])
        ocr = [dict(page, method="offline_ocr") for page in self.pages]
        empty = {"headers": {}, "rows": {}, "orientation": {}}
        self.assertEqual(locate(self.data, ocr, current), empty)
        self.assertEqual(locate(b"not a pdf", self.pages, current), empty)


def ocr_available():
    try:
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401
    except ImportError:
        return False
    return True


class PrintedFormTests(TestCase):
    """Scans print values differently from how review stores them."""

    @staticmethod
    def words(*texts):
        return [(text, 0, (i, 0, i + 1, 1), [i, 0, i + 1, 1]) for i, text in enumerate(texts)]

    def test_dates_amounts_and_names_match_their_printed_forms(self):
        from documents.regions import _find

        words = self.words("DATE", "13MAR26", "TOTAL", "12,180.48", "COST", "$8.5000", "BOSTIK", "[NC")
        self.assertEqual(_find(words, "DOC_DATE", "2026-03-13"), [[1, 0, 2, 1]])
        self.assertEqual(_find(words, "TOTAL_AMOUNT", "12180.48"), [[3, 0, 4, 1]])
        self.assertEqual(_find(words, "UNIT_PRICE", "8.50"), [[5, 0, 6, 1]])
        self.assertEqual(_find(words, "VENDOR_NAME", "Bostik, Inc."), [[6, 0, 7, 1]])
        self.assertEqual(_find(self.words("MAR", "13,", "2026"), "DOC_DATE", "2026-03-13"), [[0, 0, 3, 1]])
        self.assertEqual(_find(self.words("BOSTIK", "INC"), "VENDOR_NAME", "Bostik, Inc."), [[0, 0, 2, 1]])
        self.assertEqual(_find(words, "DOC_DATE", "2026-03-14"), [])
        self.assertEqual(_find(words, "PO_NUMBER", "13MAR"), [])


@skipUnless(ocr_available(), "Windows OCR is not installed")
class ScannedPageTests(TestCase):
    def test_sideways_scan_is_read_upright_and_located_on_the_page(self):
        data = (FIXTURES / "supplier-a.pdf").read_bytes()
        pages = analyze(data)
        with pymupdf.open(stream=data, filetype="pdf") as source, pymupdf.open() as scan:
            # Rasterise page 1 turned a quarter clockwise, as a sideways scan with no /Rotate.
            turn = pymupdf.Matrix(4, 4).prerotate(90)
            pixels = source[0].get_pixmap(matrix=turn, colorspace=pymupdf.csGRAY)
            page = scan.new_page(width=pixels.width / 4, height=pixels.height / 4)
            page.insert_image(page.rect, pixmap=pixels)
            to_scan = turn * pymupdf.Matrix(1, 0, 0, 1, -pixels.x, -pixels.y) * pymupdf.Matrix(0.25, 0.25)
            expected = {
                value: pymupdf.Rect(source[0].search_for(value)[0]) * to_scan
                for value in ("000123-A", "2026-01-15", "8.48625", "1.2345")
            }
            scanned = scan.tobytes()
        legacy = [{"text": pages[0]["text"], "issues": ["image_only"], "method": "offline_ocr"}]
        current = snapshot(pages, [1])
        current["rows"] = current["rows"][:1]
        # Intake's recorded turn is used as is: no stored text is needed to choose it.
        recorded = [
            {
                "text": "",
                "issues": ["image_only"],
                "method": "offline_ocr",
                "orientation": {"angle": 270, "method": "ocr", "certain": True},
            }
        ]
        self.assertEqual(
            locate(scanned, recorded, current, "recorded-test"), locate(scanned, legacy, current, "legacy-test")
        )
        regions = locate(scanned, legacy, current, "sideways-test")
        self.assertEqual(regions["orientation"], {"1": 270})
        found = {value: region["rects"] for found in regions["headers"].values() for value, region in found.items()}
        found["1.2345"] = regions["rows"]["0"]["cells"]["UNIT_PRICE"]
        for value, rect in expected.items():
            with self.subTest(value=value):
                self.assertEqual(len(found[value]), 1)
                overlap = rect & pymupdf.Rect(found[value][0])
                self.assertGreater(overlap.get_area(), 0.5 * rect.get_area())
