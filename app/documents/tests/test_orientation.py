from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

import pymupdf

from documents.extraction import analyze
from documents.orientation import Orientation, from_scan, from_text
from documents.tests._ocr import FakeResult, image_only_pdf, result

FIXTURES = Path(__file__).resolve().parents[3] / "phase1" / "fixtures"
TURNS = (0, 90, 180, 270)


def ocr_available() -> bool:
    try:
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401, PLC0415 -- probes the optional Windows-only extra
    except ImportError:
        return False
    return True


def scanned(page: pymupdf.Page, turn: int, scale: float = 2) -> pymupdf.Document:
    """A PDF of page rasterised a clockwise quarter turn, as a scan with no text and no /Rotate."""
    pixels = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale).prerotate(turn), colorspace=pymupdf.csGRAY)
    scan = pymupdf.open()
    target = scan.new_page(width=pixels.width / scale, height=pixels.height / scale)
    target.insert_image(target.rect, pixmap=pixels)
    return scan


class TextLayerTests(TestCase):
    def test_every_text_direction_under_every_page_rotation(self) -> None:
        # insert_text's rotate turns text counter-clockwise; /Rotate turns the page clockwise.
        for text_turn in TURNS:
            for page_turn in TURNS:
                with self.subTest(text=text_turn, page=page_turn), pymupdf.open() as pdf:
                    page = pdf.new_page()
                    for line in range(3):
                        page.insert_text(
                            (300 + 20 * line, 400 + 20 * line), "Purchase order 000123-A", rotate=text_turn
                        )
                    page.set_rotation(page_turn)
                    found = from_text(page)
                    assert found == {"angle": (text_turn - page_turn) % 360, "method": "text", "certain": True}

    def test_upright_landscape_page_is_not_turned(self) -> None:
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=792, height=612)
            page.insert_text((40, 60), "Wide landscape line item table")
            found = from_text(page)
            assert found
            assert found["angle"] == 0

    def test_mostly_one_direction_wins_and_an_even_mix_is_uncertain(self) -> None:
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((40, 60), "Body text that runs across the page")
            page.insert_text((580, 700), "Stamp", rotate=90)
            assert from_text(page) == {"angle": 0, "method": "text", "certain": True}
            page.insert_text((560, 700), "Margin note that runs upward", rotate=90)
            mixed = from_text(page)
            assert mixed
            assert not mixed["certain"]

    def test_page_without_text_has_no_text_orientation(self) -> None:
        with pymupdf.open() as pdf:
            assert from_text(pdf.new_page()) is None
            spaces = pdf.new_page()
            spaces.insert_text((40, 60), "     ")
            assert from_text(spaces) is None


UPRIGHT = result("(Purchase Order) 000123-A", "Synthetic Supplier A total 12,180.48")
SIDEWAYS = result("l1 ii", "|")


class ScanDecisionTests(TestCase):
    """How from_scan picks a quarter turn from OCR readings, with Windows OCR stood in."""

    @staticmethod
    def decide(readings: dict[int, FakeResult]) -> tuple[Orientation | None, str]:
        with (
            pymupdf.open() as pdf,
            patch("documents.orientation.recognize", side_effect=lambda _page, angle, _scale: (readings[angle], 0, 0)),
        ):
            return from_scan(pdf.new_page())

    def test_turn_with_the_most_words_wins(self) -> None:
        found = self.decide({0: result("oo pu Order"), 90: UPRIGHT, 180: SIDEWAYS, 270: SIDEWAYS})
        assert found == (
            {"angle": 90, "method": "ocr", "certain": True},
            "(Purchase Order) 000123-A\nSynthetic Supplier A total 12,180.48",
        )

    def test_close_runner_up_is_kept_but_uncertain(self) -> None:
        near = result("Purchase Order Synthetic Supplier total")
        orientation, _ = self.decide({0: near, 90: SIDEWAYS, 180: UPRIGHT, 270: SIDEWAYS})
        assert orientation == {"angle": 180, "method": "ocr", "certain": False}

    def test_scan_where_nothing_reads_keeps_its_own_turn(self) -> None:
        assert self.decide({0: result("ii :"), 90: SIDEWAYS, 180: SIDEWAYS, 270: result("Order")}) == (
            {"angle": 0, "method": "ocr", "certain": False},
            "ii :",
        )

    def test_no_installed_engine_has_no_reading(self) -> None:
        with pymupdf.open() as pdf, patch("documents.orientation.recognize", return_value=None):
            assert from_scan(pdf.new_page()) == (None, "")

    def test_intake_flags_an_uncertain_scan_for_review(self) -> None:
        near = result("Purchase Order Synthetic Supplier total")
        readings = {0: near, 90: SIDEWAYS, 180: UPRIGHT, 270: SIDEWAYS}
        with patch("documents.orientation.recognize", side_effect=lambda _page, angle, _scale: (readings[angle], 0, 0)):
            [page] = analyze(image_only_pdf())
        assert page["orientation"] == {"angle": 180, "method": "ocr", "certain": False}
        assert page["method"] == "offline_ocr"
        assert page["text"].startswith("(Purchase Order) 000123-A")
        assert "orientation_uncertain" in page["issues"]


@skipUnless(ocr_available(), "Windows OCR is not installed")
class ScanTests(TestCase):
    def test_scans_at_every_quarter_turn_are_shown_upright(self) -> None:
        with pymupdf.open(FIXTURES / "supplier-a.pdf") as source:
            for number in (1, 4, 7):
                for turn in TURNS:
                    with self.subTest(page=number, turn=turn), scanned(source[number - 1], turn) as scan:
                        found, text = from_scan(scan[0])
                        assert found == {"angle": (-turn) % 360, "method": "ocr", "certain": True}
                        assert "Synthetic Supplier A" in text

    def test_blank_scan_keeps_its_turn_and_is_uncertain(self) -> None:
        with pymupdf.open() as blank, scanned(blank.new_page(), 90) as scan:
            assert from_scan(scan[0]) == ({"angle": 0, "method": "ocr", "certain": False}, "")

    def test_intake_records_orientation_and_reads_upside_down_scans(self) -> None:
        with pymupdf.open(FIXTURES / "supplier-a.pdf") as source, scanned(source[3], 180) as scan:
            scan.insert_pdf(source, from_page=3, to_page=3)
            data = scan.tobytes()
        upside_down, text_layer = analyze(data)
        assert upside_down["orientation"] == {"angle": 180, "method": "ocr", "certain": True}
        assert upside_down["method"] == "offline_ocr"
        assert "Synthetic Supplier A" in upside_down["text"]
        assert "orientation_uncertain" not in upside_down["issues"]
        assert text_layer["orientation"] == {"angle": 0, "method": "text", "certain": True}
