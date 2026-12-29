"""Printable synthetic paperwork for a fresh, local intake rehearsal."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from decimal import Decimal

import pymupdf
from django.core.files.base import ContentFile

Color = tuple[float, float, float]
Item = tuple[str, str, str, str, str, str]
Write = Callable[..., None]

INK: Color = (0.06, 0.17, 0.26)
TEAL: Color = (0.02, 0.4, 0.37)
WASH: Color = (0.92, 0.96, 0.96)
PAPER: Color = (1.0, 1.0, 1.0)

ITEMS: tuple[Item, ...] = (
    ("00172", "BR-2", "24", "12.50", "300.00", "2 inch angled sash brush"),
    ("00485", "TR-9", "12", "18.00", "216.00", "9 inch steel paint tray"),
    ("00634", "RL-4", "48", "3.70", "177.60", "4 inch mini roller cover"),
)


def packet(reference: str) -> Iterator[ContentFile[bytes]]:  # noqa: PLR0915 -- one linear script per sample PDF
    po = f"00{reference}-A"
    shipment = f"S-{reference}"

    def sheet(  # noqa: PLR0913, PLR0917 -- page layout parameters
        pdf: pymupdf.Document, title: str, date: str, fields: list[str], page: str = "1 of 1", color: Color = INK
    ) -> tuple[pymupdf.Page, Write]:
        paper = pdf.new_page(width=612, height=792)

        def write(  # noqa: PLR0913, PLR0917 -- mirrors Page.insert_text
            x: float, y: float, text: str, size: float = 12, font: str = "helv", ink: Color = INK
        ) -> None:
            paper.insert_text((x, y), text, fontsize=size, fontname=font, color=ink)

        paper.draw_rect((0, 0, 612, 88), fill=color, color=None)
        write(36, 35, "NORTH QUAY   /   SUPPLY", 12, "hebo", PAPER)
        write(36, 68, title, 25, "hebo", PAPER)
        write(496, 65, f"Page {page}", 12, "helv", PAPER)
        write(36, 124, "Vendor name: North Quay Supply (synthetic)", 14, "hebo")
        write(36, 149, f"Document date: 2026-11-{date}")
        paper.draw_rect((36, 170, 576, 268), fill=WASH, color=None)
        for i, text in enumerate(fields):
            write(50, 195 + 26 * i, text, 14, "hebo" if not i else "helv")
        paper.draw_line((36, 733), (576, 733), color=TEAL)
        write(36, 755, "SYNTHETIC EXAMPLE    /    NOT A CLIENT RECORD    /    NOT FOR PAYMENT", 10, "hebo", TEAL)
        return paper, write

    def lines(paper: pymupdf.Page, write: Write, items: tuple[Item, ...], first: int = 1) -> None:
        write(36, 298, "Currency: USD", 12, "hebo")
        paper.draw_rect((36, 314, 576, 346), fill=INK, color=None)
        write(
            43,
            335,
            "Line | Product | Vendor item | Quantity | UOM | Unit price | Discount % | Amount",
            11,
            "cour",
            PAPER,
        )
        for i, item in enumerate(items):
            product, code, qty, price, amount, description = item
            y = 370 + 66 * i
            write(
                43,
                y,
                f"{i + first:>4} | {product:7} | {code:11} | {qty:>8} | EA  | {price:>10} |          - | {amount:>6}",
                11,
                "cour",
            )
            write(89, y + 22, description)
            paper.draw_line((36, y + 35), (576, y + 35), color=WASH, width=2)
        write(36, 610, "Subtotal for this page", 12, "hebo")
        write(475, 610, f"USD {sum(Decimal(item[4]) for item in items)}", 14, "hebo")

    with pymupdf.open() as pdf:
        for n, items in enumerate((ITEMS[:2], ITEMS[2:]), 1):
            paper, write = sheet(pdf, "Purchase Order", "04", [f"PO number: {po}", "Total amount: 693.60"], f"{n} of 2")
            lines(paper, write, items, first=1 if n == 1 else 3)
        yield ContentFile(pdf.tobytes(), name=f"order-{reference}.pdf")

    with pymupdf.open() as pdf:
        paper, write = sheet(
            pdf,
            "Invoice",
            "08",
            [f"Customer PO: {po}", f"Invoice number: INV-{reference}", "Total amount: 649.20"],
            color=TEAL,
        )
        partial = (*ITEMS[2][:2], "36", "3.70", "133.20", ITEMS[2][-1])
        lines(paper, write, (*ITEMS[:2], partial))
        write(36, 670, "Backorder: 12 mini roller covers. Not billed on this invoice.", 12, "hebo")
        yield ContentFile(pdf.tobytes(), name=f"invoice-{reference}.pdf")

    with pymupdf.open() as pdf:
        _, write = sheet(
            pdf, "Bill of Lading", "07", [f"PO number: {po}, 00{reference}-B", f"BOL number: BL-{reference}"]
        )
        write(36, 310, "Consolidated delivery", 16, "hebo")
        write(36, 340, "Two purchase orders travel under this bill of lading.")
        write(36, 365, f"Shipment: {shipment}     /     Ground service     /     2 pallets")
        _, write = sheet(pdf, "Packing Slip", "07", [f"PO number: {po}", f"Shipment number: {shipment}"])
        write(36, 310, "Packed for dispatch", 16, "hebo")
        for i, (code, _, _, _, _, description) in enumerate(ITEMS):
            write(36, 350 + i * 30, f"{code}     {description}     /     {(24, 12, 36)[i]} EA")
        _, write = sheet(pdf, "Pick List", "08", [f"PO number: {po}", f"Shipment: {shipment}"])
        write(36, 310, "Warehouse worksheet", 16, "hebo")
        write(36, 350, "00634     Mini roller covers     /     Ordered: 48 EA")
        write(36, 390, "Annotation: 12 short? Check packing slip.", 16, "heit", TEAL)
        write(36, 450, "Receiving count: ____________________")
        _, write = sheet(pdf, "Overstock Sheet", "08", ["PO number: ", f"Shipment: {shipment}"])
        write(36, 310, "Reserve location   /   A-14", 16, "hebo")
        write(36, 350, "00172     Angled sash brushes     /     6 EA")
        write(36, 420, f"Dock note: File with order {po}.", 15, "heit", TEAL)
        yield ContentFile(pdf.tobytes(), name=f"shipping-{reference}.pdf")
