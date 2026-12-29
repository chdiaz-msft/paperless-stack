import json
import shutil
import subprocess
import sys
from unittest.mock import Mock, patch

import pymupdf
import pytest

from documents.extraction import analyze
from documents.orientation import MAX_OCR_PIXELS, recognize
from documents.regions import locate
from documents.tests._ocr import image_only_pdf

_HEADER = b"level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"


def test_linux_rotation_and_word_coordinates_survive_json_without_review_ocr() -> None:
    data = image_only_pdf()
    upright = (
        _HEADER
        + b"5\t1\t1\t1\t1\t1\t560\t10\t20\t35\t97\tPO\n"
        + b"5\t1\t1\t1\t1\t2\t560\t50\t20\t90\t96\t000123-A\n"
        + b"5\t1\t1\t1\t2\t1\t490\t10\t20\t200\t94\tSynthetic\n"
        + b"5\t1\t1\t1\t2\t2\t490\t215\t20\t120\t94\tSupplier\n"
        + b"5\t1\t1\t1\t2\t3\t490\t340\t20\t50\t94\tTotal\n"
    )
    with (
        patch.object(sys, "platform", "linux"),
        patch.object(shutil, "which", return_value="/usr/bin/tesseract"),
        patch.object(subprocess, "run", side_effect=[Mock(stdout=o) for o in (_HEADER, upright, _HEADER, _HEADER)]),
    ):
        pages = analyze(data)
    assert pages[0]["orientation"] == {"angle": 90, "method": "ocr", "certain": True}
    assert pages[0]["text"] == "PO 000123-A\nSynthetic Supplier Total"
    current = {"pages": [1], "headers": {"PO_NUMBER": "000123-A"}, "evidence": {"PO_NUMBER": 1}}
    with patch("documents.orientation.recognize", side_effect=AssertionError("review retried OCR")):
        regions = locate(data, json.loads(json.dumps(pages)), current)
    assert regions["headers"]["PO_NUMBER"]["000123-A"] == {"page": 1, "rects": [[25, 10, 70, 20]]}


@pytest.mark.parametrize(
    "failure",
    [
        subprocess.TimeoutExpired("tesseract", 15),
        subprocess.CalledProcessError(1, "tesseract"),
        Mock(stdout=_HEADER + b"5\tmalformed"),
        Mock(stdout=_HEADER + b"5\t1\t1\t1\t1\t1\t-4\t10\t20\t35\t97\tInvalid\n"),
    ],
)
def test_scan_failure_does_not_drop_following_native_page(failure: Exception | Mock) -> None:
    with pymupdf.open(stream=image_only_pdf(), filetype="pdf") as pdf:
        pdf.new_page().insert_text((30, 40), "Native Invoice")
        data = pdf.tobytes()
    with (
        patch.object(sys, "platform", "linux"),
        patch.object(shutil, "which", return_value="/usr/bin/tesseract"),
        patch.object(subprocess, "run", side_effect=[failure]),
    ):
        failed, native = analyze(data)
    assert "ocr_failed" in failed["issues"]
    assert not failed["text"]
    assert not failed["ocr_words"]
    assert native["method"] == "embedded"
    assert native["text"] == "Native Invoice"


def test_large_scan_is_downsampled_before_rendering() -> None:
    with (
        pymupdf.open() as pdf,
        patch.object(sys, "platform", "linux"),
        patch.object(shutil, "which", return_value="/usr/bin/tesseract"),
        patch.object(subprocess, "run", return_value=Mock(stdout=_HEADER)),
    ):
        found = recognize(pdf.new_page(width=12000, height=8000), 270, 3)
    assert found
    _, pixels, _ = found
    assert pixels.width * pixels.height <= MAX_OCR_PIXELS
