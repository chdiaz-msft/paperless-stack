"""Which quarter turn shows a page upright, decided once at intake.

An angle is a clockwise quarter turn applied on top of the page's own /Rotate,
as pdf.js adds a viewport rotation; 0 means the page already displays upright.
Page shape is not evidence: an upright landscape table and a portrait form
scanned sideways are both wider than tall.

Text-layer pages: the reading direction of their text lines, weighted by
characters, is exact and needs no OCR.

Scanned pages: Windows' installed English OCR reads the page at each quarter
turn. Sideways readings find almost no words and upside-down readings find
fragments, so the turn with the most word-like characters wins. A scan where
nothing reads (blank, photograph) keeps its own turn; one where the runner-up
comes close is kept but marked uncertain for review.
"""

import math
import re

import pymupdf

TURNS = (0, 90, 180, 270)
_WORD = re.compile(r"[A-Za-z]{3,}|[0-9]+(?:[.,/:-][0-9]+)*")
_EDGES = ".,:;()[]$#%*'\""
MINIMUM = 20   # Fewer word-like characters than this at the best turn is not a reading.
MARGIN = 1.5   # The best turn must read this many times more than the runner-up.
MAJORITY = 0.6  # Share of a text layer's characters that must run one way.


def recognize(page, angle, scale):
    """Windows OCR of the page displayed at a clockwise quarter turn.

    Returns (OcrResult, pixmap, matrix), or None when no English engine is
    installed. ImportError propagates when the WinRT bindings are missing.
    """
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import Buffer

    engine = OcrEngine.try_create_from_language(Language("en-US"))
    if not engine:
        return None
    scale = min(scale, (OcrEngine.max_image_dimension - 1) / max(page.rect.width, page.rect.height))
    matrix = pymupdf.Matrix(scale, scale).prerotate(angle)
    pixels = page.get_pixmap(matrix=matrix, colorspace=pymupdf.csGRAY)
    buffer = Buffer(pixels.width * pixels.height)
    buffer.length = buffer.capacity
    memoryview(buffer)[:] = pixels.samples_mv
    with SoftwareBitmap.create_copy_from_buffer(
        buffer, BitmapPixelFormat.GRAY8, pixels.width, pixels.height
    ) as bitmap:
        return engine.recognize_async(bitmap).get(), pixels, matrix


def text_of(result):
    return "\n".join(line.text for line in result.lines).strip()


def score(result):
    """Characters in word-like OCR tokens: words of three letters or more, and numbers."""
    total = 0
    for line in result.lines:
        for word in line.words:
            token = word.text.strip(_EDGES)
            if _WORD.fullmatch(token) and len(token) >= 3:
                total += len(token)
    return total


def from_text(page):
    """{"angle", "method": "text", "certain"} from the text layer, or None without one."""
    weights = dict.fromkeys(TURNS, 0)
    turn = pymupdf.Matrix(page.rotation)  # Line directions are unrotated; show them as displayed.
    for block in page.get_text("dict", flags=0)["blocks"]:
        for line in block.get("lines", []):
            chars = sum(len(span["text"].strip()) for span in line["spans"])
            if not chars:
                continue
            x, y = pymupdf.Point(line["dir"]) * turn
            # Screen y points down, so atan2 is the clockwise angle the text runs at.
            weights[round(-math.degrees(math.atan2(y, x)) / 90) % 4 * 90] += chars
    total = sum(weights.values())
    if not total:
        return None
    angle = max(TURNS, key=lambda a: weights[a])
    return {"angle": angle, "method": "text", "certain": weights[angle] >= MAJORITY * total}


def from_scan(page, scale=2):
    """({"angle", "method": "ocr", "certain"}, text read at that angle) for an image-only page.

    Raises ImportError without the WinRT bindings; returns (None, "") without an engine.
    """
    readings = {}
    for angle in TURNS:
        found = recognize(page, angle, scale)
        if not found:
            return None, ""
        readings[angle] = found[0]
    scores = {angle: score(result) for angle, result in readings.items()}
    best, runner_up = sorted(TURNS, key=lambda a: (-scores[a], a))[:2]
    if scores[best] < MINIMUM:
        return {"angle": 0, "method": "ocr", "certain": False}, text_of(readings[0])
    certain = scores[best] >= MARGIN * scores[runner_up]
    return {"angle": best, "method": "ocr", "certain": certain}, text_of(readings[best])
