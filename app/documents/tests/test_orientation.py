from pathlib import Path
from unittest import TestCase, skipUnless

import pymupdf

from documents.extraction import analyze
from documents.orientation import from_scan, from_text

FIXTURES = Path(__file__).resolve().parents[3] / "phase1" / "fixtures"
TURNS = (0, 90, 180, 270)


def ocr_available():
    try:
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401
    except ImportError:
        return False
    return True


def scanned(page, turn, scale=2):
    """A PDF of page rasterised a clockwise quarter turn, as a scan with no text and no /Rotate."""
    pixels = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale).prerotate(turn), colorspace=pymupdf.csGRAY)
    scan = pymupdf.open()
    target = scan.new_page(width=pixels.width / scale, height=pixels.height / scale)
    target.insert_image(target.rect, pixmap=pixels)
    return scan


class TextLayerTests(TestCase):
    def test_every_text_direction_under_every_page_rotation(self):
        # insert_text's rotate turns text counter-clockwise; /Rotate turns the page clockwise.
        for text_turn in TURNS:
            for page_turn in TURNS:
                with self.subTest(text=text_turn, page=page_turn), pymupdf.open() as pdf:
                    page = pdf.new_page()
                    for line in range(3):
                        page.insert_text((300 + 20 * line, 400 + 20 * line), "Purchase order 000123-A",
                                         rotate=text_turn)
                    page.set_rotation(page_turn)
                    found = from_text(page)
                    self.assertEqual(found, {"angle": (text_turn - page_turn) % 360,
                                             "method": "text", "certain": True})

    def test_upright_landscape_page_is_not_turned(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=792, height=612)
            page.insert_text((40, 60), "Wide landscape line item table")
            self.assertEqual(from_text(page)["angle"], 0)

    def test_mostly_one_direction_wins_and_an_even_mix_is_uncertain(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((40, 60), "Body text that runs across the page")
            page.insert_text((580, 700), "Stamp", rotate=90)
            self.assertEqual(from_text(page), {"angle": 0, "method": "text", "certain": True})
            page.insert_text((560, 700), "Margin note that runs upward", rotate=90)
            self.assertFalse(from_text(page)["certain"])

    def test_page_without_text_has_no_text_orientation(self):
        with pymupdf.open() as pdf:
            self.assertIsNone(from_text(pdf.new_page()))


@skipUnless(ocr_available(), "Windows OCR is not installed")
class ScanTests(TestCase):
    def test_scans_at_every_quarter_turn_are_shown_upright(self):
        with pymupdf.open(FIXTURES / "supplier-a.pdf") as source:
            for number in (1, 4, 7):
                for turn in TURNS:
                    with self.subTest(page=number, turn=turn), scanned(source[number - 1], turn) as scan:
                        found, text = from_scan(scan[0])
                        self.assertEqual(found, {"angle": (-turn) % 360, "method": "ocr", "certain": True})
                        self.assertIn("Synthetic Supplier A", text)

    def test_blank_scan_keeps_its_turn_and_is_uncertain(self):
        with pymupdf.open() as blank, scanned(blank.new_page(), 90) as scan:
            self.assertEqual(from_scan(scan[0]), ({"angle": 0, "method": "ocr", "certain": False}, ""))

    def test_intake_records_orientation_and_reads_upside_down_scans(self):
        with pymupdf.open(FIXTURES / "supplier-a.pdf") as source, scanned(source[3], 180) as scan:
            scan.insert_pdf(source, from_page=3, to_page=3)
            data = scan.tobytes()
        upside_down, text_layer = analyze(data)
        self.assertEqual(upside_down["orientation"], {"angle": 180, "method": "ocr", "certain": True})
        self.assertEqual(upside_down["method"], "offline_ocr")
        self.assertIn("Synthetic Supplier A", upside_down["text"])
        self.assertNotIn("orientation_uncertain", upside_down["issues"])
        self.assertEqual(text_layer["orientation"], {"angle": 0, "method": "text", "certain": True})
