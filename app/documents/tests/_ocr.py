"""A stand-in for Windows OCR, so scanned-page logic runs where WinRT is not installed."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

import pymupdf

from documents.orientation import OcrResult

# Per clockwise quarter turn: OCR lines, each a list of (word, where it is printed in unrotated PDF points).
Reading = Sequence[Sequence[tuple[str, pymupdf.Rect]]]


@dataclass(frozen=True)
class FakeRect:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class FakeWord:
    text: str
    bounding_rect: FakeRect = field(default_factory=lambda: FakeRect(0, 0, 1, 1))


@dataclass(frozen=True)
class FakeLine:
    words: list[FakeWord]

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)


@dataclass(frozen=True)
class FakeResult:
    lines: list[FakeLine]


def image_only_pdf() -> bytes:
    """A one-page PDF holding only an image, as a scan with no text layer."""
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=200, height=300)
        page.insert_image(page.rect, pixmap=pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 20, 30), 0))
        data: bytes = pdf.tobytes()
    return data


def result(*lines: str) -> FakeResult:
    """An OCR result whose words carry no meaningful position."""
    return FakeResult([FakeLine([FakeWord(text) for text in line.split()]) for line in lines])


def recognizer(
    readings: Mapping[int, Reading],
) -> Callable[[pymupdf.Page, int, float], tuple[OcrResult, pymupdf.Pixmap, pymupdf.Matrix]]:
    """orientation.recognize reporting each word where the page, rendered at that turn, prints it."""

    def recognize(page: pymupdf.Page, angle: int, scale: float) -> tuple[OcrResult, pymupdf.Pixmap, pymupdf.Matrix]:
        matrix = pymupdf.Matrix(scale, scale).prerotate(angle)
        pixels = page.get_pixmap(matrix=matrix, colorspace=pymupdf.csGRAY)
        lines = []
        for line in readings.get(angle, []):
            words = []
            for text, rect in line:
                shown = rect * page.rotation_matrix * matrix
                words.append(
                    FakeWord(text, FakeRect(shown.x0 - pixels.x, shown.y0 - pixels.y, shown.width, shown.height))
                )
            lines.append(FakeLine(words))
        return FakeResult(lines), pixels, matrix

    return recognize
