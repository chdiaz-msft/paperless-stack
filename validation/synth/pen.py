"""Vector drawing helpers and the per-document render protocol."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import fitz

from .model import Line, Party

LETTER = (612, 792)
LETTER_LAND = (792, 612)
A4 = (595, 842)
A4_LAND = (842, 595)
LEGAL = (612, 1008)
HALF_LETTER = (612, 396)
TABLOID = (792, 1224)

BLACK = (0, 0, 0)
GREY = (0.82, 0.82, 0.82)
DARK = (0.35, 0.35, 0.35)

CODE39 = {
    "0": "nnnwwnwnn", "1": "wnnwnnnnw", "2": "nnwwnnnnw", "3": "wnwwnnnnn", "4": "nnnwwnnnw",
    "5": "wnnwwnnnn", "6": "nnwwwnnnn", "7": "nnnwnnwnw", "8": "wnnwnnwnn", "9": "nnwwnnwnn",
    "A": "wnnnnwnnw", "B": "nnwnnwnnw", "C": "wnwnnwnnn", "D": "nnnnwwnnw", "E": "wnnnwwnnn",
    "F": "nnwnwwnnn", "G": "nnnnnwwnw", "H": "wnnnnwwnn", "I": "nnwnnwwnn", "J": "nnnnwwwnn",
    "K": "wnnnnnnww", "L": "nnwnnnnww", "M": "wnwnnnnwn", "N": "nnnnwnnww", "O": "wnnnwnnwn",
    "P": "nnwnwnnwn", "Q": "nnnnnnwww", "R": "wnnnnnwwn", "S": "nnwnnnwwn", "T": "nnnnwnwwn",
    "U": "wwnnnnnnw", "V": "nwwnnnnnw", "W": "wwwnnnnnn", "X": "nwnnwnnnw", "Y": "wwnnwnnnn",
    "Z": "nwwnwnnnn", "-": "nwnnnnwnw", ".": "wwnnnnwnn", " ": "nwwnnnwnn", "*": "nwnnwnwnn",
}


class Pen:
    def __init__(self, page: fitz.Page):
        self.page = page
        self.w = page.rect.width
        self.h = page.rect.height

    def text(self, x, y, s, size=8.5, font="helv", color=BLACK, align="l"):
        if s is None:
            return
        s = str(s)
        if align != "l":
            width = fitz.get_text_length(s, fontname=font, fontsize=size)
            x -= width if align == "r" else width / 2
        self.page.insert_text((x, y), s, fontsize=size, fontname=font, color=color)

    def width(self, s, size=8.5, font="helv"):
        return fitz.get_text_length(str(s), fontname=font, fontsize=size)

    def lines(self, x, y, items, size=8.5, font="helv", lead=None):
        lead = lead or size * 1.25
        for i, s in enumerate(items):
            self.text(x, y + i * lead, s, size, font)
        return y + len(items) * lead

    def rect(self, x0, y0, x1, y1, width=0.8, fill=None, color=BLACK):
        self.page.draw_rect(fitz.Rect(x0, y0, x1, y1), color=color if width else None,
                            fill=fill, width=width or 0)

    def line(self, x0, y0, x1, y1, width=0.6, dashes=None, color=BLACK):
        self.page.draw_line((x0, y0), (x1, y1), color=color, width=width, dashes=dashes)

    def band(self, x0, y0, x1, y1, label="", size=8, fill=BLACK, color=(1, 1, 1)):
        self.rect(x0, y0, x1, y1, width=0, fill=fill)
        if label:
            self.text((x0 + x1) / 2, y1 - (y1 - y0 - size * 0.7) / 2, label, size, "hebo", color, "c")

    def checkbox(self, x, y, checked=False, size=7):
        self.rect(x, y - size, x + size, y, 0.6)
        if checked:
            self.line(x + 1, y - size / 2, x + size / 2.5, y - 1, 0.9)
            self.line(x + size / 2.5, y - 1, x + size - 1, y - size + 1, 0.9)

    def barcode(self, x, y, value, height=24, unit=0.8, human=True, size=7):
        value = "".join(c for c in str(value).upper() if c in CODE39 and c != "*")
        cursor = x
        for char in f"*{value}*":
            pattern = CODE39[char]
            for i, element in enumerate(pattern):
                w = unit * (2.6 if element == "w" else 1)
                if i % 2 == 0:
                    self.rect(cursor, y, cursor + w, y + height, width=0, fill=BLACK)
                cursor += w
            cursor += unit
        if human:
            self.text((x + cursor) / 2, y + height + size + 1, value, size, "helv", BLACK, "c")
        return cursor

    def table(self, x, y, cols, header, rows, size=7.5, lead=11, header_fill=GREY,
              header_font="hebo", grid=True, header_h=None, font="helv"):
        """cols: list of (width, align). Returns y after the table."""
        header_h = header_h or lead + 3
        xs = [x]
        for w, _ in cols:
            xs.append(xs[-1] + w)
        if header is not None:
            self.rect(x, y, xs[-1], y + header_h, 0.6, fill=header_fill)
            for (w, al), x0, label in zip(cols, xs, header):
                parts = label.split("\n")
                for k, part in enumerate(parts):
                    yy = y + header_h - 3 - (len(parts) - 1 - k) * (size + 1)
                    self._cell(x0, w, al, yy, part, size, header_font)
            y += header_h
        for row in rows:
            y += lead
            for (w, al), x0, value in zip(cols, xs, row):
                self._cell(x0, w, al, y - 3, value, size, font)
            if grid:
                self.line(x, y, xs[-1], y, 0.25, color=DARK)
        if grid and rows:
            top = y - lead * len(rows)
            for xx in xs:
                self.line(xx, top, xx, y, 0.4)
        return y

    def _cell(self, x0, w, al, y, value, size, font):
        if value is None or value == "":
            return
        if al == "r":
            self.text(x0 + w - 3, y, value, size, font, align="r")
        elif al == "c":
            self.text(x0 + w / 2, y, value, size, font, align="c")
        else:
            self.text(x0 + 3, y, value, size, font)


@dataclass
class Doc:
    id: str
    kind: str
    layout: str
    vendor: Party
    po: list | None
    date: date
    lines: list[Line] = field(default_factory=list)
    links: list | None = None           # true PO links (default: po)
    data: dict = field(default_factory=dict)
    issues: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    nature: str | None = None
    marks: bool = True                 # handwriting allowed on scanned pages

    def __post_init__(self):
        if self.links is None:
            self.links = list(self.po or [])

    def d(self, key, default=None):
        return self.data.get(key, default)


@dataclass
class Mark:
    kind: str                     # circle, check, hand, scribble, stamp, strike, initials
    box: tuple                    # x0, y0, x1, y1 in points on the vector page
    text: str = ""
    angle: float = 0
    note: str = ""


@dataclass
class Out:
    """What a layout drew: scratch page numbers plus evidence for ground truth."""
    doc: Doc
    pdf: fitz.Document
    title: str = ""
    pages: list = field(default_factory=list)          # scratch page indices
    headers: dict = field(default_factory=dict)        # name -> (value, [local pages], anchor)
    phase2: dict = field(default_factory=dict)
    rows: list = field(default_factory=list)           # (cells dict, local page)
    cells: set = field(default_factory=set)            # row cells the layout prints
    marks: dict = field(default_factory=dict)          # local page -> [Mark]
    page_sizes: dict = field(default_factory=dict)

    def new_page(self, size=LETTER):
        page = self.pdf.new_page(width=size[0], height=size[1])
        self.pages.append(page.number)
        return Pen(page), len(self.pages)

    def h(self, name, value, page, anchor):
        """Record header evidence; repeated calls with the same value add evidence pages."""
        if name in self.headers and self.headers[name][0] == value and value not in (None, []):
            old = self.headers[name]
            self.headers[name] = (value, sorted(set(old[1]) | {page}), old[2])
            return
        self.headers[name] = (value, [page] if value not in (None, []) else [], anchor)

    def p2(self, name, value, page, anchor):
        if value not in (None, "", []):
            self.phase2[name] = (value, [page], anchor)

    def row(self, cells, page):
        self.rows.append((cells, page))

    def mark(self, page, kind, box, text="", angle=0, note=""):
        if self.doc.marks:
            self.marks.setdefault(page, []).append(Mark(kind, tuple(box), text, angle, note))
