"""QR stickers that mark the first page of each document in a scanned stack."""

import io

import pymupdf
import segno

from .extraction import qr_payload

# Avery 5160-compatible US Letter label sheet: 3 x 10 labels, 2.625 x 1 in.
_INCH = 72
_COLUMNS, _ROWS = 3, 10
_LEFT, _TOP = 0.1875 * _INCH, 0.5 * _INCH
_PITCH_X, _PITCH_Y = 2.75 * _INCH, 1 * _INCH
_QR_SIZE = 0.8 * _INCH
PER_SHEET = _COLUMNS * _ROWS
MAX_STICKERS = 100 * PER_SHEET


def qr_png(number: int | None = None) -> bytes:
    buffer = io.BytesIO()
    segno.make(qr_payload(number), error="m", micro=False).save(buffer, kind="png", scale=8, border=2)
    return buffer.getvalue()


def stamp(page: pymupdf.Page, number: int | None = None, size: float = _QR_SIZE, margin: float = 0.35 * _INCH) -> None:
    """Place a sticker in the top-right corner of a page, as an operator would."""
    right, top = page.rect.width - margin, margin
    page.insert_image(pymupdf.Rect(right - size, top, right, top + size), stream=qr_png(number))


def sheet(start: int = 1, count: int = PER_SHEET) -> bytes:
    """Printable label sheets numbered start .. start + count - 1."""
    with pymupdf.open() as pdf:
        for index in range(count):
            slot = index % PER_SHEET
            if not slot:
                page = pdf.new_page(width=8.5 * _INCH, height=11 * _INCH)
            x = _LEFT + (slot % _COLUMNS) * _PITCH_X
            y = _TOP + (slot // _COLUMNS) * _PITCH_Y
            pad = (_PITCH_Y - _QR_SIZE) / 2
            number = start + index
            page.insert_image(
                pymupdf.Rect(x + pad, y + pad, x + pad + _QR_SIZE, y + pad + _QR_SIZE), stream=qr_png(number)
            )
            page.insert_text((x + _QR_SIZE + 2 * pad, y + _PITCH_Y / 2 - 2), f"Document {number:04d}", fontsize=11)
            page.insert_text((x + _QR_SIZE + 2 * pad, y + _PITCH_Y / 2 + 11), "First page only", fontsize=7)
        data: bytes = pdf.tobytes(deflate=True)
        return data
