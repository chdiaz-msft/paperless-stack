from copy import deepcopy
from pathlib import Path
from typing import ClassVar
from unittest import TestCase, skipUnless
from unittest.mock import patch

import pymupdf

from documents.extraction import Page, analyze, extract
from documents.regions import Rect, Regions, Word, _find, locate
from documents.tests._ocr import image_only_pdf, recognizer
from documents.types import JSONObject

FIXTURES = Path(__file__).resolve().parents[3] / "phase1" / "fixtures"


def snapshot(pages: list[Page], numbers: list[int], **evidence: int) -> JSONObject:
    doc = extract(pages, numbers)
    return {
        "pages": numbers,
        "headers": doc["headers"],
        "evidence": {**doc["evidence"], **evidence},
        "po_links": [],
        "rows": [dict(row, id=str(i)) for i, row in enumerate(doc["rows"])],
    }


class RegionTests(TestCase):
    data: ClassVar[bytes]
    pages: ClassVar[list[Page]]
    pdf: ClassVar[pymupdf.Document]

    @classmethod
    def setUpClass(cls) -> None:
        cls.data = (FIXTURES / "supplier-a.pdf").read_bytes()
        cls.pages = analyze(cls.data)
        cls.pdf = pymupdf.open(stream=cls.data, filetype="pdf")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.pdf.close()

    def text(self, page: int, rect: Rect) -> str:
        text: str = self.pdf[page - 1].get_textbox(pymupdf.Rect(rect)).strip()
        return text

    def test_every_located_value_reads_back_from_its_rectangle(self) -> None:
        for numbers in ([1, 2, 3], [4], [5], [7]):
            current = snapshot(self.pages, numbers)
            regions = locate(self.data, self.pages, current)
            with self.subTest(pages=numbers):
                assert "PO_NUMBER" in regions["headers"]
                for key, found in regions["headers"].items():
                    for value, header in found.items():
                        assert len(header["rects"]) == 1, key
                        assert self.text(header["page"], header["rects"][0]) == value, key
                for row in current["rows"]:
                    region = regions["rows"][row["id"]]
                    assert region["page"] == row["page"]
                    for key, [rect] in region["cells"].items():
                        assert self.text(row["page"], rect) == row[key], key
                        if key != "CURRENCY":  # Printed once above the table.
                            assert pymupdf.Rect(region["rects"][0]).contains(pymupdf.Rect(rect)), key

    def test_labelled_line_wins_over_repeated_text(self) -> None:
        # Page 3 repeats the PO in its terms text.
        po = locate(self.data, self.pages, snapshot(self.pages, [1, 2, 3], PO_NUMBER=3))
        region = po["headers"]["PO_NUMBER"]["000123-A"]
        assert region["page"] == 3
        assert round(self.pdf[2].search_for("PO_NUMBER: 000123-A")[0].y0 - region["rects"][0][1], 1) == 0
        # Page 4's total equals its unit price and line amount.
        current = snapshot(self.pages, [4])
        regions = locate(self.data, self.pages, current)
        [total] = regions["headers"]["TOTAL_AMOUNT"]["12.5000"]["rects"]
        assert total[3] < regions["rows"]["0"]["rects"][0][1]

    def test_unlocatable_values_have_no_region(self) -> None:
        current = snapshot(self.pages, [4])
        current["headers"]["DOC_ID"] = "NOT-PRINTED"
        current["evidence"]["DOC_ID"] = 4
        current["rows"][0]["INTERNAL_PRODUCT_NUMBER"] = "edited"
        regions = locate(self.data, self.pages, current)
        assert "DOC_ID" not in regions["headers"]
        assert regions["rows"] == {}

    def test_normalised_value_highlights_its_only_labelled_line(self) -> None:
        current = snapshot(self.pages, [4])
        current["headers"]["VENDOR_NAME"] = "Canonical Vendor"
        region = locate(self.data, self.pages, current)["headers"]["VENDOR_NAME"]["Canonical Vendor"]
        assert self.text(4, region["rects"][0]) == "Synthetic Supplier A"

    def test_sources_analysed_before_methods_were_recorded(self) -> None:
        current = snapshot(self.pages, [4])
        legacy = deepcopy(self.pages)
        for page in legacy:
            del page["method"]
        assert locate(self.data, legacy, current) == locate(self.data, self.pages, current)
        assert "PO_NUMBER" in locate(self.data, legacy, current)["headers"]

    def test_unreadable_sources_never_raise(self) -> None:
        current = snapshot(self.pages, [4])
        ocr: list[Page] = [{**page, "method": "offline_ocr"} for page in self.pages]
        empty: Regions = {"headers": {}, "rows": {}, "orientation": {}}
        assert locate(self.data, ocr, current) == empty
        assert locate(b"not a pdf", self.pages, current) == empty


def ocr_available() -> bool:
    try:
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401, PLC0415 -- probes the optional Windows-only extra
    except ImportError:
        return False
    return True


class PrintedFormTests(TestCase):
    """Scans print values differently from how review stores them."""

    @staticmethod
    def words(*texts: str) -> list[Word]:
        return [(text, 0, (i, 0, i + 1, 1), [i, 0, i + 1, 1]) for i, text in enumerate(texts)]

    def test_dates_amounts_and_names_match_their_printed_forms(self) -> None:
        words = self.words("DATE", "13MAR26", "TOTAL", "12,180.48", "COST", "$8.5000", "BOSTIK", "[NC")
        assert _find(words, "DOC_DATE", "2026-03-13") == [[1, 0, 2, 1]]
        assert _find(words, "TOTAL_AMOUNT", "12180.48") == [[3, 0, 4, 1]]
        assert _find(words, "UNIT_PRICE", "8.50") == [[5, 0, 6, 1]]
        assert _find(words, "VENDOR_NAME", "Bostik, Inc.") == [[6, 0, 7, 1]]
        assert _find(self.words("MAR", "13,", "2026"), "DOC_DATE", "2026-03-13") == [[0, 0, 3, 1]]
        assert _find(self.words("BOSTIK", "INC"), "VENDOR_NAME", "Bostik, Inc.") == [[0, 0, 2, 1]]
        assert _find(words, "DOC_DATE", "2026-03-14") == []
        assert _find(words, "PO_NUMBER", "13MAR") == []
        assert _find(words, "DOC_DATE", "13/03/2026") == []
        assert _find(words, "UNIT_PRICE", "n/a") == []


def word(x0: float, y0: float, x1: float, y1: float) -> pymupdf.Rect:
    return pymupdf.Rect(x0, y0, x1, y1)


class OcrLocationTests(TestCase):
    """Scanned pages located through stand-in OCR words, mapped back to PDF points."""

    data = image_only_pdf()
    upright: ClassVar[list[Page]] = [
        {
            "text": "PO 000123-A",
            "issues": ["image_only"],
            "method": "offline_ocr",
            "orientation": {"angle": 0, "method": "ocr", "certain": True},
        }
    ]

    def test_headers_and_rows_are_found_on_a_scan(self) -> None:
        reading = [
            [("PO", word(10, 10, 20, 20)), ("000123-A", word(25, 10, 70, 20))],
            [("13MAR26", word(10, 30, 50, 40))],
            [("BOSTIK", word(10, 50, 45, 60)), ("[NC", word(50, 50, 65, 60))],
            [("TOTAL", word(10, 70, 40, 80)), ("12,180.48", word(45, 70, 90, 80))],
            [("PRD-100", word(10, 100, 50, 110)), ("2", word(60, 100, 65, 110)), ("$8.5000", word(70, 100, 100, 110))],
            [("Subtotal", word(10, 130, 50, 140)), ("8.50", word(60, 130, 80, 140))],
        ]
        current = {
            "pages": [1],
            "headers": {
                "PO_NUMBER": ["000123-A"],
                "DOC_DATE": "2026-03-13",
                "VENDOR_NAME": "Bostik, Inc.",
                "TOTAL_AMOUNT": "12180.48",
                "DOC_ID": "",
                "SHIPMENT_NO": "S-1",
            },
            "evidence": {"DOC_DATE": 1, "VENDOR_NAME": 1, "TOTAL_AMOUNT": 1, "SHIPMENT_NO": 2},
            "po_links": [{"key": "000123-A", "page": 1}],
            "rows": [
                {
                    "id": "r1",
                    "page": 1,
                    "INTERNAL_PRODUCT_NUMBER": "PRD-100",
                    "ORDERED_QUANTITY": "2",
                    "UNIT_PRICE": "8.50",
                },
                {"id": "r2", "page": 1, "INTERNAL_PRODUCT_NUMBER": "NOT-PRINTED"},
            ],
        }
        with patch("documents.orientation.recognize", side_effect=recognizer({0: reading})) as ocr:
            regions = locate(self.data, self.upright, current, "ocr-locate-test")
            # Intake recorded the upright turn, so only that turn is read, and only once per source page.
            assert locate(self.data, self.upright, current, "ocr-locate-test") == regions
        assert [call.args[1] for call in ocr.call_args_list] == [0]
        assert regions == {
            "headers": {
                "PO_NUMBER": {"000123-A": {"page": 1, "rects": [[25, 10, 70, 20]]}},
                "DOC_DATE": {"2026-03-13": {"page": 1, "rects": [[10, 30, 50, 40]]}},
                "VENDOR_NAME": {"Bostik, Inc.": {"page": 1, "rects": [[10, 50, 45, 60]]}},
                "TOTAL_AMOUNT": {"12180.48": {"page": 1, "rects": [[45, 70, 90, 80]]}},
            },
            "rows": {
                "r1": {
                    "page": 1,
                    "rects": [[10, 100, 100, 110]],
                    "cells": {
                        "INTERNAL_PRODUCT_NUMBER": [[10, 100, 50, 110]],
                        "ORDERED_QUANTITY": [[60, 100, 65, 110]],
                        "UNIT_PRICE": [[70, 100, 100, 110]],
                    },
                }
            },
            "orientation": {},
        }

    def test_unrecorded_turn_is_the_one_agreeing_with_stored_text(self) -> None:
        legacy: list[Page] = [{"text": "PO 000123-A", "issues": ["image_only"], "method": "offline_ocr"}]
        current = {"pages": [1], "headers": {"PO_NUMBER": "000123-A"}, "evidence": {"PO_NUMBER": 1}, "rows": []}
        readings = {
            0: [[("P0", word(10, 10, 20, 20)), ("O00l23-A", word(25, 10, 70, 20))]],
            90: [[("PO", word(10, 10, 20, 20)), ("000123-A", word(25, 10, 70, 20))]],
        }
        with patch("documents.orientation.recognize", side_effect=recognizer(readings)):
            regions = locate(self.data, legacy, current, "ocr-turn-test")
        assert regions["orientation"] == {"1": 90}
        assert regions["headers"] == {"PO_NUMBER": {"000123-A": {"page": 1, "rects": [[25, 10, 70, 20]]}}}

    def test_scans_without_windows_ocr_have_no_regions(self) -> None:
        current = {"pages": [1], "headers": {"PO_NUMBER": "000123-A"}, "evidence": {"PO_NUMBER": 1}, "rows": []}
        with patch("documents.orientation.recognize", side_effect=ImportError):
            assert locate(self.data, self.upright, current, "ocr-missing-test") == {
                "headers": {},
                "rows": {},
                "orientation": {},
            }


@skipUnless(ocr_available(), "Windows OCR is not installed")
class ScannedPageTests(TestCase):
    def test_sideways_scan_is_read_upright_and_located_on_the_page(self) -> None:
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
        legacy: list[Page] = [{"text": pages[0]["text"], "issues": ["image_only"], "method": "offline_ocr"}]
        current = snapshot(pages, [1])
        current["rows"] = current["rows"][:1]
        # Intake's recorded turn is used as is: no stored text is needed to choose it.
        recorded: list[Page] = [
            {
                "text": "",
                "issues": ["image_only"],
                "method": "offline_ocr",
                "orientation": {"angle": 270, "method": "ocr", "certain": True},
            }
        ]
        assert locate(scanned, recorded, current, "recorded-test") == locate(scanned, legacy, current, "legacy-test")
        regions = locate(scanned, legacy, current, "sideways-test")
        assert regions["orientation"] == {"1": 270}
        found = {value: region["rects"] for found in regions["headers"].values() for value, region in found.items()}
        found["1.2345"] = regions["rows"]["0"]["cells"]["UNIT_PRICE"]
        for value, rect in expected.items():
            with self.subTest(value=value):
                assert len(found[value]) == 1
                overlap = rect & pymupdf.Rect(found[value][0])
                assert overlap.get_area() > 0.5 * rect.get_area()
