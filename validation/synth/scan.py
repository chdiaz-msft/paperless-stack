"""Turn vector pages into convincing scans, photos and faxes, with handwriting."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import io
import math
import os
from pathlib import Path

import fitz
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

FONT_DIRS = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", Path("/usr/share/fonts"),
             Path("/usr/local/share/fonts"), Path.home() / ".fonts", Path("/Library/Fonts"),
             Path("/System/Library/Fonts")]
HAND_FONTS = ["Inkfree.ttf", "segoepr.ttf", "BRADHITC.TTF", "mvboli.ttf", "Caveat-Regular.ttf",
              "IndieFlower-Regular.ttf", "DejaVuSans-Oblique.ttf"]
STAMP_FONTS = ["arialbd.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf"]
_FONT_CACHE = {}


def find_font(names):
    for name in names:
        for base in FONT_DIRS:
            if not base.exists():
                continue
            direct = base / name
            if direct.exists():
                return str(direct)
            for hit in base.rglob(name):
                return str(hit)
    return None


def font(kind, size):
    key = (kind, int(size))
    if key not in _FONT_CACHE:
        path = find_font(HAND_FONTS if kind == "hand" else STAMP_FONTS)
        _FONT_CACHE[key] = ImageFont.truetype(path, int(size)) if path else ImageFont.load_default()
    return _FONT_CACHE[key]


def fonts_used():
    return {"hand": Path(find_font(HAND_FONTS) or "PIL default").name,
            "stamp": Path(find_font(STAMP_FONTS) or "PIL default").name}


@dataclass(frozen=True)
class Scan:
    dpi: int = 200
    mode: str = "bw"            # bw | gray | color
    rotate: int = 0             # clockwise rotation of the content on the scanned sheet
    skew: float = 0.0           # small rotation in degrees (+ = counter-clockwise)
    noise: float = 0.0006       # speckle density
    blur: float = 0.0
    fade: float = 0.0           # 0..1 contrast loss
    edge: bool = True           # dark scanner-lid streak at the left edge
    holes: bool = False         # three-hole punch shadows
    stain: bool = False         # coffee ring
    bleed: bool = False         # mirrored show-through from the reverse side
    fax: bool = False           # fax header, low vertical resolution
    photo: bool = False         # phone photo: perspective, shadow, background
    marks: bool = True          # draw handwriting / stamps the layout requested
    ocr: str | None = None      # None | clean | noisy  (hidden searchable text layer)
    jpeg: int = 0               # >0: JPEG quality for gray/color embedding

    def with_(self, **kw):
        return replace(self, **kw)

    def describe(self):
        effects = [name for name in ("edge", "holes", "stain", "bleed", "fax", "photo") if getattr(self, name)]
        if self.noise > 0.002:
            effects.append("heavy-speckle")
        if self.blur:
            effects.append(f"blur-{self.blur}")
        if self.fade:
            effects.append(f"fade-{self.fade}")
        return effects


INK = 38
STAMP_INK = 110


def _jitter(rng, n, amp):
    return rng.normal(0, amp, n)


def draw_mark(img, mark, scale, rng, color_mode):
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = [v * scale for v in mark.box]
    ink = (25, 35, 110) if color_mode == "color" else INK
    width = max(2, int(scale * 1.1))
    if mark.kind == "circle":
        cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2 + 2 * scale, (y1 - y0) / 2 + 2 * scale
        start = rng.uniform(0, 2 * math.pi)
        turns = rng.uniform(1.05, 1.25)
        t = np.linspace(start, start + 2 * math.pi * turns, 80)
        wob = 1 + _jitter(rng, len(t), 0.03)
        pts = [(cx + rx * w * math.cos(a), cy + ry * w * math.sin(a)) for a, w in zip(t, wob)]
        d.line(pts, fill=ink, width=width, joint="curve")
    elif mark.kind == "check":
        h = y1 - y0
        pts = [(x0, y0 + h * 0.55), (x0 + (x1 - x0) * 0.35, y1), (x1 + h * 0.6, y0 - h * 0.4)]
        pts = [(x + rng.normal(0, scale * 0.6), y + rng.normal(0, scale * 0.6)) for x, y in pts]
        d.line(pts, fill=ink, width=width, joint="curve")
    elif mark.kind == "strike":
        d.line([(x0, y0 + rng.normal(0, 1)), (x1, y1 + rng.normal(0, 1))], fill=ink, width=width)
    elif mark.kind == "scribble":
        loops = rng.integers(3, 6)
        pts = []
        for k in range(int(loops) * 30):
            t = k / 30
            pts.append((x0 + (x1 - x0) * (t / loops) + (x1 - x0) * 0.18 * math.sin(t * 2 * math.pi + rng.normal(0, 0.05)),
                        y0 + (y1 - y0) * (0.5 + 0.45 * math.sin(t * 2 * math.pi * 0.5 + 1.3) * math.cos(t * 3.1))))
        d.line(pts, fill=ink, width=width, joint="curve")
    elif mark.kind in ("hand", "initials"):
        lines = mark.text.split("\n")
        size = max(12, (y1 - y0) / max(1, len(lines)) * 0.95)
        f = font("hand", size)
        layer = Image.new("L", (int(x1 - x0 + size * 4), int(y1 - y0 + size * 2)), 0)
        ld = ImageDraw.Draw(layer)
        for k, text in enumerate(lines):
            ld.text((size * 0.3, k * size * 0.95), text, font=f, fill=255)
        if mark.angle:
            layer = layer.rotate(mark.angle, expand=True, resample=Image.BICUBIC)
        paint = Image.new(img.mode, layer.size, ink)
        img.paste(paint, (int(x0), int(y0)), layer)
    elif mark.kind == "stamp":
        lines = mark.text.split("\n")
        size = max(12, (y1 - y0) / (len(lines) + 0.8))
        f = font("stamp", size)
        layer = Image.new("L", (int(x1 - x0), int(y1 - y0)), 0)
        ld = ImageDraw.Draw(layer)
        ld.rectangle([2, 2, layer.width - 3, layer.height - 3], outline=200, width=max(2, int(scale)))
        for k, text in enumerate(lines):
            ld.text((layer.width / 2, size * 0.5 + k * size * 1.05), text, font=f, fill=200, anchor="ma")
        arr = np.array(layer, dtype=np.float32)
        arr *= (rng.random(arr.shape) > 0.18)
        layer = Image.fromarray(arr.astype(np.uint8)).rotate(mark.angle, expand=True, resample=Image.BICUBIC)
        paint = Image.new(img.mode, layer.size, (170, 30, 40) if color_mode == "color" else STAMP_INK)
        img.paste(paint, (int(x0), int(y0)), layer)


def rasterize(page: fitz.Page, marks, scan: Scan, rng):
    """Return (PIL image, ocr_words) for one vector page."""
    mode_color = scan.mode == "color" or scan.photo
    pix = page.get_pixmap(dpi=scan.dpi, colorspace=fitz.csRGB if mode_color else fitz.csGRAY, alpha=False)
    img = Image.frombytes("RGB" if mode_color else "L", (pix.width, pix.height), pix.samples)
    scale = scan.dpi / 72
    words = []
    if scan.ocr and scan.rotate == 0 and abs(scan.skew) < 0.6:
        words = [(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]
    if scan.marks:
        for mark in marks:
            draw_mark(img, mark, scale, rng, "color" if mode_color else "gray")
    W, H = img.size
    if scan.bleed:
        ghost = ImageOps.mirror(img.convert("L")).filter(ImageFilter.GaussianBlur(scale * 1.2))
        g = np.array(ghost, dtype=np.float32)
        base = np.array(img.convert("L"), dtype=np.float32)
        mixed = np.minimum(base, 255 - (255 - g) * 0.13)
        img = Image.fromarray(mixed.astype(np.uint8)).convert(img.mode)
    if scan.stain:
        d = ImageDraw.Draw(img)
        cx, cy, r = W * rng.uniform(0.55, 0.8), H * rng.uniform(0.15, 0.7), W * 0.09
        for k in range(6):
            rr = r + k * scale * 0.7
            d.ellipse([cx - rr, cy - rr * 0.95, cx + rr, cy + rr * 0.95],
                      outline=(150, 120, 80) if mode_color else 200, width=max(1, int(scale * 0.8)))
    if scan.holes:
        d = ImageDraw.Draw(img)
        for fy in (0.12, 0.5, 0.88):
            cx, cy, r = 0.42 * 72 * scale, H * fy, 0.14 * 72 * scale
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(30, 30, 30) if mode_color else 40)
    if scan.fax:
        d = ImageDraw.Draw(img)
        f = font("stamp", 9 * scale)
        d.text((20 * scale, 6 * scale), "MAR-24-2026 14:07  FROM: 555 0127 PURCHASING   TO: 15550142   P.001/003",
               font=f, fill=0)
    if scan.rotate:
        img = img.rotate(-scan.rotate, expand=True)
    if scan.skew:
        fill = (250, 250, 248) if mode_color else 250
        img = img.rotate(scan.skew, resample=Image.BICUBIC, expand=False, fillcolor=fill)
    arr = np.array(img, dtype=np.float32)
    if scan.fade:
        arr = 255 - (255 - arr) * (1 - scan.fade)
        arr += 18 * scan.fade
    if scan.edge and not scan.photo:
        h = arr.shape[0]
        widths = np.clip(np.cumsum(rng.normal(0, 0.6, h)) * 0.3 + scale * 4, scale * 1, scale * 12).astype(int)
        for row in range(0, h, 4):
            arr[row:row + 4, : widths[row]] *= 0.25
    if scan.noise:
        n = int(arr.shape[0] * arr.shape[1] * scan.noise)
        ys, xs = rng.integers(0, arr.shape[0], n), rng.integers(0, arr.shape[1], n)
        arr[ys, xs] = 30
        ys, xs = rng.integers(0, arr.shape[0], n // 2), rng.integers(0, arr.shape[1], n // 2)
        arr[ys, xs] = 255
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    if scan.blur:
        img = img.filter(ImageFilter.GaussianBlur(scan.blur * scale / 2))
    if scan.fax:
        small = img.resize((img.width, img.height // 2), Image.NEAREST)
        img = small.resize((img.width, img.height), Image.NEAREST)
    if scan.photo:
        img = photograph(img.convert("RGB"), rng)
    elif scan.mode == "bw":
        img = img.convert("L").point(lambda v: 255 if v > 150 else 0, mode="1")
    elif scan.mode == "gray":
        img = img.convert("L")
    return img, words


def photograph(img, rng):
    """Simulate a phone photo of a sheet on a desk."""
    W, H = img.size
    bg = Image.new("RGB", (int(W * 1.12), int(H * 1.10)), (92, 74, 58))
    noise = np.array(bg, dtype=np.float32) + rng.normal(0, 9, (bg.height, bg.width, 1))
    bg = Image.fromarray(np.clip(noise, 0, 255).astype(np.uint8))
    tint = np.array(img, dtype=np.float32) * np.array([0.97, 0.95, 0.9])
    img = Image.fromarray(tint.astype(np.uint8))
    m = int(W * 0.05)
    quad = (rng.integers(0, m), rng.integers(0, m), rng.integers(0, m), H - rng.integers(0, m),
            W - rng.integers(0, m), H - rng.integers(0, m), W - rng.integers(0, m), rng.integers(0, m))
    warped = img.transform(img.size, Image.QUAD, [int(v) for v in quad], resample=Image.BICUBIC,
                           fillcolor=(92, 74, 58))
    bg.paste(warped, (int(W * 0.06), int(H * 0.05)))
    arr = np.array(bg, dtype=np.float32)
    gx = np.linspace(0.62, 1.04, arr.shape[1])[None, :, None]
    gy = np.linspace(1.0, 0.8, arr.shape[0])[:, None, None]
    arr = np.clip(arr * gx * gy, 0, 255)
    return Image.fromarray(arr.astype(np.uint8)).rotate(rng.uniform(-3, 3), resample=Image.BICUBIC,
                                                        fillcolor=(80, 64, 50))


OCR_CONFUSIONS = {"0": "O", "O": "0", "1": "l", "l": "1", "5": "S", "S": "5", "8": "B", "B": "8", "-": "~",
                  "2": "Z", "6": "b", "/": "l", ".": ",", "I": "1"}


def encode(img, scan: Scan):
    buf = io.BytesIO()
    if img.mode == "1":
        img.save(buf, format="PNG", optimize=True)
    elif scan.jpeg or img.mode == "RGB":
        img.save(buf, format="JPEG", quality=scan.jpeg or 70, optimize=True)
    else:
        img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def place(out_pdf, img, scan: Scan, words, rng):
    """Insert a raster as a new PDF page; optionally overlay invisible OCR text."""
    w_pt, h_pt = img.width * 72 / scan.dpi, img.height * 72 / scan.dpi
    page = out_pdf.new_page(width=w_pt, height=h_pt)
    page.insert_image(page.rect, stream=encode(img, scan))
    for x0, y0, x1, y1, text in words:
        if scan.ocr == "noisy":
            text = "".join(OCR_CONFUSIONS.get(c, c) if rng.random() < 0.08 else c for c in text)
        size = max(3, (y1 - y0) * 0.86)
        try:
            page.insert_text((x0, y1 - (y1 - y0) * 0.2), text, fontsize=size, fontname="helv", render_mode=3)
        except ValueError:
            pass
    return page
