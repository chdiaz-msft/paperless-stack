"""Which quarter turn shows a page upright, decided once at intake.

An angle is a clockwise quarter turn applied on top of the page's own /Rotate,
as pdf.js adds a viewport rotation; 0 means the page already displays upright.
Page shape is not evidence: an upright landscape table and a portrait form
scanned sideways are both wider than tall.

Text-layer pages: the reading direction of their text lines, weighted by
characters, is exact and needs no OCR.

Scanned pages: Tesseract on Linux or Windows' English OCR reads each quarter
turn. Sideways readings find almost no words and upside-down readings find
fragments, so the turn with the most word-like characters wins. A scan where
nothing reads (blank, photograph) keeps its own turn; one where the runner-up
comes close is kept but marked uncertain for review.
"""

import math
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from typing import NamedTuple, Protocol, TypeAlias, TypedDict

import pymupdf

TURNS = (0, 90, 180, 270)
_WORD = re.compile(r"[A-Za-z]{3,}|[0-9]+(?:[.,/:-][0-9]+)*")
_EDGES = ".,:;()[]$#%*'\""
MINIMUM = 20  # Fewer word-like characters than this at the best turn is not a reading.
MARGIN = 1.5  # The best turn must read this many times more than the runner-up.
MAJORITY = 0.6  # Share of a text layer's characters that must run one way.
WORD_LENGTH = 3  # Shortest OCR token that counts as a word.
MAX_OCR_PIXELS = 4_000_000
_MAX_EDGE = 4096
_MAX_IMAGE_PIXELS = 40_000_000
_MAX_TSV_BYTES = 512 * 1024
_MIN_CONFIDENCE = 50

# Text, line, upright pixel box, unrotated PDF rect. JSON arrays survive a DB round trip.
Word: TypeAlias = tuple[str, int, tuple[float, float, float, float], list[float]]


class Orientation(TypedDict):
    """The clockwise quarter turn that shows a page upright, and how it was found."""

    angle: int
    method: str
    certain: bool


class OcrRect(Protocol):
    @property
    def x(self) -> float: ...
    @property
    def y(self) -> float: ...
    @property
    def width(self) -> float: ...
    @property
    def height(self) -> float: ...


class OcrWord(Protocol):
    @property
    def text(self) -> str: ...
    @property
    def bounding_rect(self) -> OcrRect: ...


class OcrLine(Protocol):
    @property
    def text(self) -> str: ...
    @property
    def words(self) -> Sequence[OcrWord]: ...


class OcrResult(Protocol):
    """Shared subset of the local OCR engines' results."""

    @property
    def lines(self) -> Sequence[OcrLine]: ...


class _Rect(NamedTuple):
    x: int
    y: int
    width: int
    height: int


class _Word(NamedTuple):
    text: str
    bounding_rect: _Rect
    confidence: float


class _Line(NamedTuple):
    words: list[_Word]

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)


class _Result(NamedTuple):
    lines: list[_Line]
    origin: tuple[int, int]
    matrix: pymupdf.Matrix


def _parse_tsv(data: bytes, pixels: pymupdf.Pixmap, matrix: pymupdf.Matrix) -> _Result:
    if len(data) > _MAX_TSV_BYTES or not data.startswith(b"level\tpage_num\t"):
        raise ValueError("Invalid OCR output")
    lines: dict[tuple[str, ...], _Line] = {}
    for row in data.decode().splitlines()[1:]:
        level, page, block, para, line, _, left, top, width, height, confidence, text = row.split("\t", 11)
        if level != "5" or not text.strip():
            continue
        box = _Rect(int(left), int(top), int(width), int(height))
        if not (0 <= box.x < box.x + box.width <= pixels.width and 0 <= box.y < box.y + box.height <= pixels.height):
            raise ValueError("Invalid OCR coordinates")
        lines.setdefault((page, block, para, line), _Line([])).words.append(_Word(text, box, float(confidence)))
    return _Result(list(lines.values()), (pixels.x, pixels.y), matrix)


def _tesseract(page: pymupdf.Page, angle: int, scale: float) -> tuple[OcrResult, pymupdf.Pixmap, pymupdf.Matrix] | None:
    executable = shutil.which("tesseract")
    if not executable:
        return None
    width, height = page.rect.width, page.rect.height
    if not (0 < width < math.inf and 0 < height < math.inf):
        raise ValueError("Invalid scan dimensions")
    if sum(image[2] * image[3] for image in page.get_images()) > _MAX_IMAGE_PIXELS:
        raise ValueError("Oversized scan")
    scale = min(scale, _MAX_EDGE / max(width, height), math.sqrt(MAX_OCR_PIXELS / (width * height)))
    matrix = pymupdf.Matrix(scale, scale).prerotate(angle)
    if (page.rect * matrix).irect.get_area() > MAX_OCR_PIXELS:
        # Outward rounding of fractional page edges can push the raster over budget.
        matrix = pymupdf.Matrix(scale * 0.99, scale * 0.99).prerotate(angle)
    pixels = page.get_pixmap(matrix=matrix, colorspace=pymupdf.csGRAY)
    try:
        completed = subprocess.run(  # noqa: S603 -- trusted executable, fixed options, no shell
            [executable, "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"],
            input=pixels.tobytes("png"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=True,
        )
    except subprocess.SubprocessError:
        raise RuntimeError("OCR engine failed") from None
    return _parse_tsv(completed.stdout, pixels, matrix), pixels, matrix


def recognize(page: pymupdf.Page, angle: int, scale: float) -> tuple[OcrResult, pymupdf.Pixmap, pymupdf.Matrix] | None:
    """OCR of the page displayed at a clockwise quarter turn.

    Returns (OcrResult, pixmap, matrix), or None when no English engine is
    installed. ImportError propagates when the WinRT bindings are missing.
    """
    if sys.platform == "linux":
        return _tesseract(page, angle, scale)
    from winrt.windows.globalization import Language  # noqa: PLC0415 -- optional Windows-only extra
    from winrt.windows.graphics.imaging import (  # noqa: PLC0415 -- optional Windows-only extra
        BitmapPixelFormat,
        SoftwareBitmap,
    )
    from winrt.windows.media.ocr import OcrEngine  # noqa: PLC0415 -- optional Windows-only extra
    from winrt.windows.storage.streams import Buffer  # noqa: PLC0415 -- optional Windows-only extra

    engine = OcrEngine.try_create_from_language(Language("en-US"))
    if not engine:
        return None
    scale = min(scale, (OcrEngine.max_image_dimension - 1) / max(page.rect.width, page.rect.height))
    matrix = pymupdf.Matrix(scale, scale).prerotate(angle)
    pixels = page.get_pixmap(matrix=matrix, colorspace=pymupdf.csGRAY)
    buffer = Buffer(pixels.width * pixels.height)
    buffer.length = buffer.capacity
    memoryview(buffer)[:] = pixels.samples_mv
    with SoftwareBitmap.create_copy_from_buffer(buffer, BitmapPixelFormat.GRAY8, pixels.width, pixels.height) as bitmap:
        return engine.recognize_async(bitmap).get(), pixels, matrix


def text_of(result: OcrResult) -> str:
    return "\n".join(line.text for line in result.lines).strip()


def located_words(page: pymupdf.Page, result: OcrResult, origin: tuple[int, int], matrix: pymupdf.Matrix) -> list[Word]:
    back = ~matrix * page.derotation_matrix
    words: list[Word] = []
    for number, line in enumerate(result.lines):
        for word in line.words:
            b = word.bounding_rect
            x, y = origin[0] + b.x, origin[1] + b.y
            upright = (x, y, x + b.width, y + b.height)
            rect = pymupdf.Rect(upright) * back
            words.append((word.text, number, upright, [round(value, 2) for value in rect.normalize()]))
    return words


def score(result: OcrResult) -> int:
    """Characters in word-like OCR tokens: words of three letters or more, and numbers."""
    total = 0
    for line in result.lines:
        for word in line.words:
            if isinstance(word, _Word) and word.confidence < _MIN_CONFIDENCE:
                continue
            token = word.text.strip(_EDGES)
            if _WORD.fullmatch(token) and len(token) >= WORD_LENGTH:
                total += len(token)
    return total


def from_text(page: pymupdf.Page) -> Orientation | None:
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


def from_scan(
    page: pymupdf.Page, scale: float = 2, *, evidence: list[Word] | None = None
) -> tuple[Orientation | None, str]:
    """({"angle", "method": "ocr", "certain"}, text read at that angle) for an image-only page.

    Raises ImportError without the WinRT bindings; returns (None, "") without an engine.
    """
    readings: dict[int, OcrResult] = {}
    for angle in TURNS:
        found = recognize(page, angle, scale)
        if not found:
            return None, ""
        readings[angle] = found[0]
    scores = {angle: score(result) for angle, result in readings.items()}
    best, runner_up = sorted(TURNS, key=lambda a: (-scores[a], a))[:2]
    certain = scores[best] >= MINIMUM and scores[best] >= MARGIN * scores[runner_up]
    if scores[best] < MINIMUM:
        best = 0
    reading = readings[best]
    if evidence is not None and isinstance(reading, _Result):
        evidence.extend(located_words(page, reading, reading.origin, reading.matrix))
    return {"angle": best, "method": "ocr", "certain": certain}, text_of(reading)
