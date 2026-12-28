"""Build a synthetic scanned stack: many documents in one PDF, a QR sticker on each first page."""

import json
import random
from collections.abc import Collection
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pymupdf
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from typing_extensions import override

from documents.stickers import stamp

FIXTURES = settings.BASE_DIR.parent / "phase1" / "fixtures"
DEFAULT_SOURCES = ("supplier-a", "supplier-b")


def catalogue(source_ids: Collection[str] = DEFAULT_SOURCES) -> list[tuple[Path, str, str, list[int]]]:
    """Logical documents from the fixture manifest: (source path, id, type, pages)."""
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    found = [
        (FIXTURES / Path(s["path"]).name, d["id"], d["doc_type"], d["pages"])
        for s in manifest["sources"]
        if s["id"] in source_ids
        for d in s["documents"]
    ]
    if not found:
        raise CommandError(f"No fixture documents for {', '.join(source_ids)}.")
    return found


def build(  # noqa: PLR0913 -- independent fixture generation options
    count: int,
    *,
    seed: int = 0,
    numbered: bool = True,
    unstickered: Collection[int] = (),
    scan: bool = False,
    source_ids: Collection[str] = DEFAULT_SOURCES,
) -> tuple[bytes, list[list[int]], list[str]]:
    """Return (pdf bytes, expected groups, document ids). Groups are 1-based page lists."""
    documents = catalogue(source_ids)
    rng = random.Random(seed)  # noqa: S311 -- reproducible fixture order
    picks = [documents[i % len(documents)] for i in range(count)]
    rng.shuffle(picks)
    opened: dict[Path, pymupdf.Document] = {}
    groups, ids = [], []
    with ExitStack() as files, pymupdf.open() as stack:
        for index, (path, doc_id, _, pages) in enumerate(picks):
            if path not in opened:
                opened[path] = files.enter_context(pymupdf.open(path))
            source = opened[path]
            first = stack.page_count
            for number in pages:
                stack.insert_pdf(source, from_page=number - 1, to_page=number - 1)
            if index not in unstickered:
                stamp(stack[first], index + 1 if numbered else None)
            groups.append(list(range(first + 1, stack.page_count + 1)))
            ids.append(doc_id)
        output = files.enter_context(_rasterize(stack)) if scan else stack
        data = output.tobytes(deflate=True, garbage=3)
    return data, groups, ids


def _rasterize(pdf: pymupdf.Document, dpi: int = 200) -> pymupdf.Document:
    """Image-only pages, like a scanner's output (needs offline OCR to read text)."""
    scanned = pymupdf.open()
    for index in range(pdf.page_count):
        page = pdf[index]
        pixmap = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        out = scanned.new_page(width=page.rect.width, height=page.rect.height)
        out.insert_image(out.rect, stream=pixmap.tobytes("jpeg", jpg_quality=80))
    return scanned


class Command(BaseCommand):
    help = "Write a synthetic stack PDF with a QR sticker on each document's first page, plus its answer key."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("output", type=Path, help="Stack PDF to write; the answer key goes beside it.")
        parser.add_argument("--documents", type=int, default=100)
        parser.add_argument("--seed", type=int, default=0)
        parser.add_argument("--plain", action="store_true", help="Unnumbered DLAB-DOC stickers.")
        parser.add_argument(
            "--unstickered",
            type=int,
            nargs="*",
            default=[],
            help="1-based document positions to leave without a sticker.",
        )
        parser.add_argument("--scan", action="store_true", help="Rasterize pages like a scanner.")
        parser.add_argument(
            "--sources",
            nargs="+",
            default=list(DEFAULT_SOURCES),
            help="Fixture source ids from phase1/fixtures/manifest.json.",
        )

    @override
    def handle(self, *args: Any, **options: Any) -> None:
        output: Path = options["output"]
        documents: int = options["documents"]
        unstickered: list[int] = options["unstickered"]
        if documents < 1:
            raise CommandError("--documents must be at least 1.")
        data, groups, ids = build(
            documents,
            seed=options["seed"],
            numbered=not options["plain"],
            scan=options["scan"],
            source_ids=options["sources"],
            unstickered={n - 1 for n in unstickered},
        )
        output.write_bytes(data)
        key = output.with_suffix(".json")
        key.write_text(
            json.dumps(
                {
                    "documents": [
                        {"position": n, "fixture": i, "pages": g}
                        for n, (i, g) in enumerate(zip(ids, groups, strict=True), 1)
                    ],
                    "unstickered": sorted(unstickered),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        pages = groups[-1][-1]
        self.stdout.write(f"Wrote {output} ({documents} documents, {pages} pages) and {key}.")
