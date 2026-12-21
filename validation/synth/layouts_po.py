"""PO / receiving collection layouts.

Each layout draws one logical document into ``out`` and records, as it draws,
which labels anchor each required header and which row cells it prints. Ground
truth is therefore derived from what is actually on the page.
"""

from __future__ import annotations

from decimal import Decimal

from .model import BUYER, CARRIERS, fmt_amount, fmt_date, money
from .pen import (A4_LAND, BLACK, DARK, GREY, LETTER, LETTER_LAND, Out)


def chunks(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)] or [[]]


def q(value, dp=0):
    if value is None:
        return ""
    value = Decimal(value)
    return f"{value:,.{dp}f}" if dp else f"{int(value):,}"


def cells(**values):
    return {k: (None if v in (None, "") else str(v)) for k, v in values.items()}


def buyer_block(pen, x, y, label="SHIP TO:", size=8, warehouse=True, font="helv"):
    pen.text(x, y, label, size, "hebo")
    rows = [BUYER.extra["short"]] + ([BUYER.extra["warehouse"]] if warehouse else []) + list(BUYER.address)
    pen.lines(x, y + size * 1.3, rows, size, font)


# ---------------------------------------------------------------------------
# Buyer ERP purchase order (printed landscape, often scanned sideways)
# ---------------------------------------------------------------------------

def buyer_po(out: Out):
    doc = out.doc
    v = doc.vendor
    out.title = "PURCHASE ORDER"
    po = doc.po[0] if doc.po else ""
    per_page = doc.d("rows_per_page", 19)
    pages = chunks(doc.lines, per_page)
    hdisc = Decimal(doc.d("header_discount", "0"))
    p4 = Decimal("0.0001")

    def net4(l):  # the PO prints standard cost at 4 dp; everything derives from the printed value
        price = l.price.quantize(p4)
        return (price * (100 - (l.discount or 0)) / 100).quantize(p4)

    subtotal = money(sum((l.ordered * net4(l) for l in doc.lines), Decimal(0)))
    disc_amt = money(subtotal * hdisc / 100)
    total = subtotal - disc_amt
    units = sum((l.ordered for l in doc.lines), Decimal(0))
    weight = sum((l.weight for l in doc.lines), Decimal(0))
    cases = (units / 12).to_integral_value()
    out.cells |= {"line_number", "internal_product_number", "vendor_item_number", "ordered_quantity",
                  "uom", "description", "unit_price", "discount_percent"}
    for index, group in enumerate(pages, 1):
        pen, page = out.new_page(LETTER_LAND)
        W = pen.w
        pen.text(40, 40, BUYER.extra["short"].replace("", " ").strip(), 26, "hebo")
        pen.text(40, 54, f"{BUYER.address[0].title()} - {BUYER.address[1].title()}", 6.5)
        pen.text(40, 62, f"{BUYER.phone} - Fax {BUYER.phone[:-1]}9", 6.5)
        pen.rect(470, 22, 570, 52, 0.8)
        pen.text(520, 34, "PURCHASE", 10, "hebo", align="c")
        pen.text(520, 46, "ORDER", 10, "hebo", align="c")
        pen.table(570, 22, [(82, "c"), (60, "c"), (30, "c")], ["P.O. NUMBER", "DATE", "PAGE"],
                  [[po, fmt_date(doc.date, doc.d("date_fmt", "ddmonyy")), str(index)]], size=8, lead=14)
        if doc.d("program"):
            pen.text(540, 70, doc.d("program"), 8.5)
        pen.text(40, 90, "VENDOR:", 7, "hebo")
        pen.lines(80, 90, [v.vendor_no, v.printed.upper(), *[a.upper() for a in v.address]], 8)
        pen.text(300, 104, "BILL TO:", 7, "hebo")
        pen.lines(300, 113, [BUYER.extra["short"], BUYER.extra["warehouse"], *BUYER.address], 8)
        buyer_block(pen, 540, 95)
        y = 160
        pen.table(24, y, [(70, "l"), (90, "l"), (60, "l"), (140, "l"), (380, "l")],
                  ["REQ SHIP DATE", "SHIP VIA", "FOB", "TERMS", ""],
                  [[doc.d("req_ship", "AT ONCE"), doc.d("ship_via", "BEST WAY"), doc.d("fob", ""),
                    doc.d("terms", "2% 60 DAYS"), ""]], size=7.5, lead=12)
        pen.band(24, y + 27, 764, y + 37, "", fill=GREY)
        pen.text(28, y + 35, "SPECIAL INSTRUCTIONS", 7, "hebo")
        pen.text(28, y + 47, doc.d("instructions", doc.d("program", "")), 8)
        if index == 1:
            out.h("PO_NUMBER", [po] if po else None, page, "P.O. NUMBER")
            out.h("DOC_DATE", doc.date.isoformat(), page, "DATE")
            out.h("VENDOR_NAME", v.name, page, "VENDOR:")
            out.h("DOC_TYPE", "Purchase Order", page, "PURCHASE ORDER")
            out.p2("VENDOR_NO", v.vendor_no, page, "VENDOR:")
            out.p2("VENDOR_NAME_PRINTED", v.printed.upper(), page, "VENDOR:")
            out.p2("REQ_SHIP_DATE", doc.d("req_ship", "AT ONCE"), page, "REQ SHIP DATE")
            out.p2("SHIP_VIA", doc.d("ship_via", "BEST WAY"), page, "SHIP VIA")
            out.p2("TERMS", doc.d("terms", "2% 60 DAYS"), page, "TERMS")
            out.p2("PROGRAM_NAME", doc.d("program"), page, "SPECIAL INSTRUCTIONS")
        cols = [(26, "c"), (58, "l"), (50, "l"), (46, "c"), (46, "c"), (34, "c"), (290, "l"),
                (58, "r"), (50, "r"), (82, "r")]
        rows = []
        for l in group:
            rows.append([str(l.number), l.product, l.vendor_item, q(l.ordered), "", l.uom,
                         f"{l.vendor_item} {l.description}", f"{l.price:.4f}",
                         f"{l.discount:.2f}%" if l.discount else "", f"{net4(l):.5f}"])
        ty = y + 56
        end = pen.table(24, ty, cols, ["LINE\nNO.", "HPCS\nITEM NO.", "VENDOR\nITEM NO.", "QUANTITY\nORDERED",
                                       "QUANTITY\nRECEIVED", "STOCK\nU/M", "PRODUCT\nDESCRIPTION",
                                       "STANDARD\nCOST", "LINE\nDISCOUNT", "OUR\nCOST"],
                        rows, size=7.5, lead=13.5, header_h=20, grid=False)
        for k, l in enumerate(group):
            yy = ty + 20 + 13.5 * (k + 1)
            out.row(cells(line_number=l.number, internal_product_number=l.product, vendor_item_number=l.vendor_item,
                          ordered_quantity=l.ordered, uom=l.uom, description=f"{l.vendor_item} {l.description}",
                          unit_price=f"{l.price:.4f}", discount_percent=l.discount), page)
            out.mark(page, "circle", (24 + 26 + 58 + 50 + 46 + 12, yy - 9, 24 + 26 + 58 + 50 + 46 + 34, yy),
                     q(l.ordered), note="received quantity circled")
        pen.rect(24, ty, 764, 520, 0.6)
        foot = 520
        pen.lines(28, foot + 10, [
            "- OUR ORDER IS TO BE ENTERED IN ACCORDANCE WITH PRICES,", "  DELIVERY AND SPECIFICATIONS SHOWN ABOVE",
            "- MERCHANDISE SHIPPED AFTER THE 20TH OF THE MONTH MUST BE", "  BILLED AS OF THE 1ST OF THE FOLLOWING MONTH",
            "- OUR P.O. NUMBER MUST APPEAR ON ALL PACKING LISTS AND INVOICES"], 5.5, lead=6.2)
        pen.lines(330, foot + 10, [
            "- ALL PURCHASE ORDERS MUST BE CONFIRMED WITHIN 48 HOURS OF RECEIPT",
            "- AN APPOINTMENT IS REQUIRED FOR ALL SHIPMENTS - CALL 555-0142",
            "- PRODUCT MUST BE SHIPPED ON A STANDARD PALLET 40 X 48 ONLY",
            "- PALLET HEIGHT NOT TO EXCEED 54in"], 5.5, lead=6.2)
        last = index == len(pages)
        if last:
            pen.text(620, foot + 12, "Sub Total", 7.5, "hebo")
            pen.text(760, foot + 12, fmt_amount(subtotal), 8, align="r")
            pen.text(620, foot + 22, f"{hdisc:.2f} % DISC", 7.5)
            pen.text(760, foot + 22, fmt_amount(disc_amt), 8, align="r")
            out.p2("SUBTOTAL", str(subtotal), page, "Sub Total")
            out.p2("DISCOUNT_PCT", str(hdisc), page, "% DISC")
        pen.rect(24, foot + 50, 764, foot + 66, 0.6)
        pen.text(28, foot + 61, "TOTAL UNITS", 6.5, "hebo")
        pen.text(210, foot + 61, "TOTAL CASES", 6.5, "hebo")
        pen.text(400, foot + 61, "TOTAL WEIGHT", 6.5, "hebo")
        pen.text(600, foot + 61, "TOTAL COST", 6.5, "hebo")
        if last:
            pen.text(150, foot + 61, q(units), 8, align="r")
            pen.text(330, foot + 61, q(cases, 2), 8, align="r")
            pen.text(560, foot + 61, q(weight, 2), 8, align="r")
            pen.text(760, foot + 61, fmt_amount(total), 9, "hebo", align="r")
            out.h("TOTAL_AMOUNT", str(total), page, "TOTAL COST")
            out.p2("TOTAL_UNITS", q(units).replace(",", ""), page, "TOTAL UNITS")
            out.p2("TOTAL_WEIGHT", str(weight), page, "TOTAL WEIGHT")
        else:
            pen.text(700, foot + 61, "CONTINUED", 8, "hebo", align="r")
        pen.text(680, foot + 80, "PURCHASING DEPARTMENT", 9, align="c")
        pen.text(680, foot + 87, "AUTHORIZED SIGNATURE", 4.5, align="c")
        out.mark(page, "stamp", (380, 330, 470, 372), f"RECEIVED\n{fmt_date(doc.d('received', doc.date), 'mon-dd-yyyy')}",
                 angle=-4, note="received stamp") if index == 1 and doc.d("stamp", True) else None
    out.p2("PAGE_COUNT", str(len(pages)), 1, "PAGE")
    out.p2("LINE_COUNT", str(len(doc.lines)), len(pages), "LINE NO.")


# ---------------------------------------------------------------------------
# Buyer ERP pick list (monospace, hand annotated)
# ---------------------------------------------------------------------------

def buyer_pick(out: Out):
    doc = out.doc
    v = doc.vendor
    out.title = "PICK LIST"
    po = doc.po[0] if doc.po else doc.d("po_text", "")
    pages = chunks(doc.lines, doc.d("rows_per_page", 26))
    for index, group in enumerate(pages, 1):
        pen, page = out.new_page(LETTER)
        pen.text(20, 40, f"PO # {po:<12} Vendor   {v.vendor_no}   {v.printed.upper()[:30]}", 7.5, "cour")
        pen.text(560, 40, f"Page  {index}", 7.5, "cour")
        if doc.d("print_date"):
            pen.text(20, 50, f"Printed {fmt_date(doc.date, 'mmddyy')}", 7.5, "cour")
        pen.text(330, 70, "PICK PICK", 7, "cour")
        pen.text(20, 80, "Ln#  Product & Description", 7, "cour")
        pen.text(330, 80, "Qty  UOM     Qty Ord   Unit Bin Loc       PRTY UN #", 7, "cour")
        pen.line(20, 84, 600, 84, 0.4, dashes="[2 1] 0")
        y = 102
        for l in group:
            pen.text(20, y, f"{l.number:>3}  {l.product}  {l.vendor_item[:10]:<10} {l.description[:30]}", 7, "cour")
            pen.text(330, y, f"{q(l.picked):>4}:0 {l.uom:<4} {q(l.ordered, 2):>9}   {l.uom:<4} {l.bin}  00{l.number % 30:02d}", 7, "cour")
            out.mark(page, "circle", (378, y - 10, 418, y + 3), note="pick quantity circled")
            y += 25
        if index == 1:
            out.h("PO_NUMBER", [po] if doc.po else None, page, "PO #")
            out.h("DOC_TYPE", "Pick List", page, "Product & Description / PICK Qty")
            out.h("VENDOR_NAME", v.name, page, "Vendor")
            out.p2("VENDOR_NO", v.vendor_no, page, "Vendor")
            if doc.d("print_date"):
                out.h("DOC_DATE", doc.date.isoformat(), page, "Printed")
            elif doc.d("hand_date", True):
                out.h("DOC_DATE", doc.date.isoformat(), page, "handwritten")
                out.mark(page, "hand", (260, 20, 360, 50), fmt_date(doc.date, "mdyy"), angle=2, note="handwritten date")
            else:
                out.h("DOC_DATE", None, page, None)
        if index == len(pages):
            out.mark(page, "hand", (220, min(y + 10, 740), 330, min(y + 40, 770)), doc.d("picker", "Marisol"),
                     note="picker name")
    for overrides in doc.d("qty_changes", []):
        line_no, new = overrides
        line = doc.lines[line_no - 1]
        local = (line_no - 1) // doc.d("rows_per_page", 26) + 1
        yy = 102 + 25 * ((line_no - 1) % doc.d("rows_per_page", 26))
        out.mark(local, "strike", (382, yy - 3, 414, yy - 3), note="quantity struck through")
        out.mark(local, "hand", (380, yy + 2, 430, yy + 16), str(new), note=f"handwritten quantity {new} replaces {q(line.ordered)}")
    out.p2("LINE_COUNT", str(len(doc.lines)), len(pages), "Ln#")


# ---------------------------------------------------------------------------
# Overstock sheet (buyer form; PO may be blank or handwritten)
# ---------------------------------------------------------------------------

def buyer_overstock(out: Out):
    doc = out.doc
    out.title = "OVERSTOCK SHEET"
    pen, page = out.new_page(LETTER)
    pen.text(306, 50, BUYER.printed, 11, "hebo", align="c")
    pen.text(306, 72, "OVERSTOCK SHEET", 16, "hebo", align="c")
    pen.text(306, 86, "Return completed sheet to Inventory Control with the overstock tag", 7, align="c")
    labels = [("DATE:", 110), ("PO #:", 135), ("VENDOR:", 160), ("RECEIVED BY:", 185), ("ENTERED BY:", 210)]
    for label, y in labels:
        pen.text(50, y, label, 9, "hebo")
        pen.line(140, y + 2, 400, y + 2, 0.6)
    mode = doc.d("po_mode", "typed")
    po = doc.po[0] if doc.po else ""
    if doc.d("typed_date", True):
        pen.text(145, 110, fmt_date(doc.date, "mmddyyyy"), 10, "cour")
        out.h("DOC_DATE", doc.date.isoformat(), page, "DATE:")
    else:
        out.mark(page, "hand", (145, 94, 300, 114), fmt_date(doc.date, "mdyy"), note="handwritten date")
        out.h("DOC_DATE", doc.date.isoformat(), page, "handwritten")
    if mode == "typed":
        pen.text(145, 135, po, 10, "cour")
        out.h("PO_NUMBER", [po], page, "PO #:")
    elif mode == "handwritten":
        out.mark(page, "hand", (145, 118, 300, 139), po, note="handwritten PO")
        out.h("PO_NUMBER", [po], page, "handwritten")
    else:
        out.h("PO_NUMBER", None, page, None)
    if doc.d("vendor_typed", True):
        pen.text(145, 160, doc.vendor.printed.upper(), 10, "cour")
        out.h("VENDOR_NAME", doc.vendor.name, page, "VENDOR:")
    else:
        out.mark(page, "hand", (145, 144, 330, 164), doc.vendor.printed.split()[0], note="handwritten vendor")
        out.h("VENDOR_NAME", doc.vendor.name, page, "handwritten")
    out.mark(page, "hand", (145, 169, 260, 189), doc.d("received_by", "J. Okafor"), note="received by")
    out.h("DOC_TYPE", "Overstock Sheet", page, "OVERSTOCK SHEET")
    rows = [[l.product, l.description[:34], q(l.ordered - (l.picked or 0) or l.ordered // 4 or 1), l.bin] for l in doc.lines]
    end = pen.table(50, 240, [(90, "l"), (230, "l"), (60, "r"), (130, "l")],
                    ["PRODUCT NO", "DESCRIPTION", "QTY", "STOCK LOCATION"], rows + [["", "", "", ""]] * 4,
                    size=8.5, lead=18)
    units = sum(int(r[2].replace(",", "")) for r in rows)
    pen.text(380, end + 22, "TOTAL UNITS:", 9, "hebo")
    pen.text(560, end + 22, str(units), 10, "cour", align="r")
    out.p2("TOTAL_UNITS", str(units), page, "TOTAL UNITS:")
    out.p2("LINE_COUNT", str(len(rows)), page, "PRODUCT NO")


# ---------------------------------------------------------------------------
# Vendor invoices
# ---------------------------------------------------------------------------

def _invoice_totals(doc):
    lines = doc.lines
    sub = money(sum((l.amount(l.shipped) for l in lines), Decimal(0)))
    freight = Decimal(doc.d("freight", "0"))
    total = sub + freight - Decimal(doc.d("inv_discount", "0"))
    return sub, freight, total


def inv_classic(out: Out):
    """Distributor invoice: logo box, No./Date/P.O. Number block, ORDERED/BACK ORD/SHIPPED grid."""
    doc = out.doc
    v = doc.vendor
    out.title = "INVOICE"
    sub, freight, total = _invoice_totals(doc)
    pages = chunks(doc.lines, doc.d("rows_per_page", 30))
    out.cells |= {"line_number", "ordered_quantity", "backordered_quantity", "shipped_quantity",
                  "vendor_item_number", "description", "unit_price", "discount_percent", "line_amount"}
    for index, group in enumerate(pages, 1):
        pen, page = out.new_page(LETTER)
        pen.rect(40, 34, 150, 74, 1.4)
        pen.text(95, 60, v.printed.split()[0].upper(), 15, "hebo", align="c")
        pen.text(95, 70, "Quality Since 1961", 6, "heit", align="c")
        pen.lines(170, 30, [v.printed], 10, "hebo")
        pen.lines(170, 44, [*v.address, f"Tel : {v.phone}", f"Fax : {v.phone[:-1]}8",
                            f"Email : sales@{v.key}.example"], 7.5)
        pen.text(560, 34, "INVOICE", 15, "hebo", align="r")
        pen.text(560, 46, f"Page: {index}", 8, align="r")
        pen.lines(400, 64, ["No.:", "Date:", "Page:", "P.O. Number:"], 8.5, lead=12)
        po_text = doc.d("po_text", ", ".join(doc.po or []))
        pen.lines(470, 64, [doc.d("doc_id"), fmt_date(doc.date, doc.d("date_fmt", "mdy")), str(index)], 8.5, "hebo", lead=12)
        pen.text(470, 100, po_text, 8.5, "hebo")
        if index == 1:
            out.h("DOC_ID", doc.d("doc_id"), page, "No.:")
            out.h("DOC_DATE", doc.date.isoformat(), page, "Date:")
            out.h("PO_NUMBER", doc.po, page, "P.O. Number:")
            out.h("VENDOR_NAME", v.name, page, "letterhead")
            out.h("DOC_TYPE", "Invoice", page, "INVOICE")
            out.p2("VENDOR_ORDER_NO", doc.d("order_no"), page, "Our Order No.")
            out.p2("TERMS", doc.d("terms", "2% 60, NET 60"), page, "Inv. Due Date Terms")
        pen.text(40, 128, "Bill To:", 8)
        pen.lines(70, 138, [BUYER.extra["short"], *BUYER.address], 8)
        pen.text(330, 128, "Ship To:", 8)
        pen.lines(360, 138, [BUYER.extra["short"], *BUYER.address], 8)
        pen.text(90, 190, f"Shipping Agent Code : {doc.d('agent', 'PICKUP')}", 7.5)
        pen.text(260, 190, "Service : GROUND", 7.5)
        pen.text(400, 190, "Tracking No.:", 7.5)
        pen.table(40, 196, [(70, "c"), (60, "c"), (60, "c"), (60, "c"), (60, "c"), (70, "c"), (110, "c"), (40, "c")],
                  ["Our Order No.", "Order Date", "Acct No.", "SalesMan", "Ship Date", "Collect/3rd Party",
                   "Inv. Due Date Terms", "Disc %"],
                  [[doc.d("order_no"), fmt_date(doc.d("order_date", doc.date), "mdy"), BUYER.extra["short"][:3] + "005",
                    "HOUSE", fmt_date(doc.date, "mdy"), "", doc.d("terms", "2% 60, NET 60"), "0"]],
                  size=7, lead=11, header_fill=None)
        cols = [(32, "c"), (40, "r"), (44, "r"), (44, "r"), (50, "c"), (190, "l"), (48, "r"), (40, "r"), (54, "r")]
        rows = []
        for l in group:
            shipped = l.shipped if l.shipped else None
            amt = l.amount(l.shipped) if l.shipped else None
            rows.append([str(l.number), q(l.ordered), q(l.backordered) if l.backordered else "",
                         q(shipped) if shipped is not None else "", l.vendor_item, l.description,
                         f"{l.price:.3f}", f"{l.discount}" if l.discount else "", fmt_amount(amt) if amt else ""])
            out.row(cells(line_number=l.number, ordered_quantity=l.ordered,
                          backordered_quantity=l.backordered if l.backordered else None,
                          shipped_quantity=shipped, vendor_item_number=l.vendor_item, description=l.description,
                          unit_price=f"{l.price:.3f}", discount_percent=l.discount,
                          line_amount=amt), page)
        ty = 240
        pen.table(40, ty, cols, ["SEQ\nNo.", "ORDERE\nD", "BACK ORD", "SHIPPED", "ITEM NO.", "PRODUCT DESC.",
                                 "Unit\nPrice", "LINE\nDISC.", "EXT.\nPRICE"],
                  rows, size=7, lead=11.5, header_fill=None, grid=False, header_h=20)
        for k, l in enumerate(group):
            yy = ty + 20 + 11.5 * (k + 1)
            if l.shipped:
                out.mark(page, "check", (166, yy - 9, 176, yy + 1), note="shipped qty ticked")
        if index == len(pages):
            pen.text(60, 660, "REMIT PAYMENT TO :", 8.5, "hebo")
            pen.lines(60, 672, list(v.extra.get("remit", (v.printed.upper(), *v.address))), 8)
            pen.text(60, 712, "ANY SHORTAGE MUST BE REPORTED WITHIN 5 DAYS OF RECEIPT.", 6.5, "hebo")
            labels = [("Total Amount :", sub), ("Line Discount :", Decimal(0)),
                      ("Inv Disc Applied :", Decimal(doc.d("inv_discount", "0"))),
                      ("Total Savings :", Decimal(0)), ("Freight :", freight), ("Invoice Total(USD) :", total)]
            for k, (label, value) in enumerate(labels):
                pen.text(380, 664 + k * 13, label, 8.5, "hebo")
                pen.text(560, 664 + k * 13, fmt_amount(value), 8.5, "hebo" if k in (0, 5) else "helv", align="r")
            out.h("TOTAL_AMOUNT", str(total), page, "Invoice Total(USD) :")
            out.p2("SUBTOTAL", str(sub), page, "Total Amount :")
            out.p2("FREIGHT_AMOUNT", str(freight), page, "Freight :")
            out.mark(page, "scribble", (150, 120, 300, 200), note="approval scribble over bill-to") if doc.d("scribble", True) else None
    out.p2("PAGE_COUNT", str(len(pages)), 1, "Page:")


def inv_material(out: Out):
    """Manufacturer invoice: remit block, big invoice number, Material/Price Qty/Inv Qty grid, terms page."""
    doc = out.doc
    v = doc.vendor
    out.title = "INVOICE"
    sub, freight, total = _invoice_totals(doc)
    per = doc.d("rows_per_page", 3)
    groups = chunks(doc.lines, per)
    printed_pages = len(groups) + (1 if doc.d("terms_page", True) else 0)
    out.cells |= {"vendor_item_number", "description", "internal_product_number", "invoiced_quantity",
                  "uom", "unit_price", "line_amount"}
    for index, group in enumerate(groups, 1):
        pen, page = out.new_page(LETTER)
        pen.text(36, 44, f"Remit Payment To:  {v.printed}", 9, "hebo")
        pen.lines(80, 54, ["PO Box 735090", "Chicago Ridge, IL 60999-5090"], 7)
        pen.text(36, 76, "ACH/WIRE:  FIRST FICTIONAL BANK, N.A.   Account No: 0000000000   Routing No: 000000000", 6.5)
        pen.text(36, 86, f"Submit payment details: ar@{v.key}.example", 6.5)
        pen.text(306, 64, v.printed.split()[0].upper(), 22, "hebo", align="c")
        pen.text(470, 48, "INVOICE", 10, "hebo", align="c")
        pen.text(470, 66, doc.d("doc_id"), 13, "hebo", align="c")
        pen.text(450, 92, "Date", 9, "hebo", align="c")
        pen.text(560, 92, "Page", 9, "hebo", align="c")
        pen.text(450, 104, fmt_date(doc.date, "mon-dd-yyyy"), 9, align="c")
        pen.text(560, 104, f"{index} / {printed_pages}", 9, align="c")
        if index == 1:
            pen.text(90, 160, f"Bill To {doc.d('account', '95176')}", 9, "hebo")
            pen.lines(90, 172, [BUYER.extra["short"], *BUYER.address], 9)
            pen.text(360, 160, f"Ship to {doc.d('account', '95176')}", 9, "hebo")
            pen.lines(360, 172, [BUYER.extra["short"], *BUYER.address], 9)
            left = [("Customer Account Number:", doc.d("account", "95176")), ("Terms of Payment:", doc.d("terms", "Net 30")),
                    ("Purchase Order Number:", ", ".join(doc.po or [])), ("Order Number:", doc.d("order_no"))]
            right = [("Shipping Ref No :", doc.d("ship_ref")), ("Shipping Date:", fmt_date(doc.date, "mon-dd-yyyy")),
                     ("Delivery Term :", "DAP"), ("Carrier :", doc.d("carrier", "WESTERN MOTOR FREIGHT")),
                     ("Freight Term:", "PREPAID"), ("Pro Number:", doc.d("pro"))]
            for k, (a, b) in enumerate(left):
                pen.text(40, 260 + k * 12, a, 8.5, "hebo")
                pen.text(190, 260 + k * 12, b, 8.5, "hebo" if "Purchase" in a else "helv")
            for k, (a, b) in enumerate(right):
                pen.text(360, 260 + k * 12, a, 8.5, "hebo")
                pen.text(450, 260 + k * 12, b, 8.5)
            pen.text(30, 352, "FRAUD PREVENTION: If the banking information shown above does not match the customer's "
                              "banking information on file, email us for confirmation.", 6.5, "hebo")
            pen.text(30, 370, f"PLEASE SEND REMITTANCE ADVICE TO THE E-MAIL ADDRESS : ar@{v.key}.example", 6.5)
            out.h("DOC_ID", doc.d("doc_id"), page, "INVOICE")
            out.h("DOC_DATE", doc.date.isoformat(), page, "Date")
            out.h("PO_NUMBER", doc.po, page, "Purchase Order Number:")
            out.h("VENDOR_NAME", v.name, page, "Remit Payment To:")
            out.h("DOC_TYPE", "Invoice", page, "INVOICE")
            out.p2("VENDOR_ORDER_NO", doc.d("order_no"), page, "Order Number:")
            out.p2("CUSTOMER_ACCOUNT_NO", doc.d("account", "95176"), page, "Customer Account Number:")
            out.p2("TRACKING_NUMBER", doc.d("pro"), page, "Pro Number:")
            out.p2("TERMS", doc.d("terms", "Net 30"), page, "Terms of Payment:")
            out.mark(page, "scribble", (300, 250, 420, 360), note="approval scribble across shipping block")
            ty = 392
        else:
            ty = 130
        rows = []
        for l in group:
            rows.append([l.vendor_item, l.description, f"{l.shipped:.1f} {l.uom}", f"{q(l.shipped)} /PC",
                         f"{l.price:.2f}/{l.uom}", fmt_amount(l.amount(l.shipped))])
        end = pen.table(30, ty, [(80, "c"), (200, "l"), (64, "r"), (64, "r"), (70, "r"), (70, "r")],
                        ["Material", "Description", "Price Qty\nUOM", "Inv Qty\nUOM", "Unit Price", "Amount"],
                        [], size=8.5, header_fill=None, header_h=26)
        y = end + 18
        for l in group:
            pen.text(70, y, l.vendor_item, 8, align="c")
            pen.lines(116, y, [l.description, "BAGS 50 LB/P48" if l.uom == "BAG" else "PALLET QTY 48",
                               f"Customer SKU : {l.product}"], 8)
            pen.text(404, y, f"{l.shipped:.1f} {l.uom}", 8, align="r")
            pen.text(468, y, f"{q(l.shipped)} /PC", 8, align="r")
            pen.text(536, y, f"{l.price:.2f}/{l.uom}", 8, align="r")
            pen.text(600, y, fmt_amount(l.amount(l.shipped)), 8, align="r")
            out.row(cells(vendor_item_number=l.vendor_item, description=l.description, internal_product_number=l.product,
                          invoiced_quantity=l.shipped, uom=l.uom, unit_price=f"{l.price:.2f}",
                          line_amount=l.amount(l.shipped)), page)
            out.mark(page, "check", (408, y - 10, 420, y + 2), note="qty tick")
            y += 62
        if index == len(groups):
            pen.text(470, y + 10, "Net Amount", 7.5, align="r")
            pen.text(600, y + 10, fmt_amount(sub), 8, align="r")
            for k, tax in enumerate(["State Tax", "County Tax", "City Tax"]):
                pen.text(430, y + 24 + k * 10, tax, 7, align="r")
                pen.text(470, y + 24 + k * 10, "0.00 %", 7)
                pen.text(540, y + 24 + k * 10, "0", 7, align="r")
            pen.text(250, y + 60, f"Payment Date  {fmt_date(doc.d('due', doc.date), 'mon-dd-yyyy')}", 9, "hebo")
            pen.text(500, y + 60, "To Pay  USD", 8, "hebo", align="r")
            pen.text(600, y + 60, fmt_amount(total), 9, "hebo", align="r")
            out.h("TOTAL_AMOUNT", str(total), page, "To Pay  USD")
            out.p2("SUBTOTAL", str(sub), page, "Net Amount")
        pen.text(306, 700, "Subject to the terms on the last page.", 9, "hebo", align="c")
        pen.text(306, 718, f"{v.printed}  {', '.join(v.address)}   Tel: {v.phone}", 7, align="c")
    if doc.d("terms_page", True):
        pen, page = out.new_page(LETTER)
        pen.text(470, 48, "INVOICE", 10, "hebo", align="c")
        pen.text(470, 66, doc.d("doc_id"), 13, "hebo", align="c")
        pen.text(560, 104, f"{printed_pages} / {printed_pages}", 9, align="c")
        pen.text(306, 140, "TERMS AND CONDITIONS OF SALE", 11, "hebo", align="c")
        para = ("1. Acceptance. These terms govern every sale by Seller. 2. Prices are subject to change without "
                "notice. 3. Payment is due per the terms stated on the invoice face. 4. Claims for shortage must be "
                "made within 5 days of receipt. 5. Title and risk pass per the delivery term shown. ")
        words = (para * 9).split()
        y, line = 170, ""
        for w in words:
            if pen.width(line + " " + w, 7) > 520:
                pen.text(46, y, line, 7)
                y, line = y + 10, w
            else:
                line = f"{line} {w}".strip()
        pen.text(46, y, line, 7)
    out.p2("PAGE_COUNT", str(printed_pages), 1, "Page")


def inv_edi(out: Out):
    """EDI 810 rendered to HTML and printed from a browser (URL footer, nested segments)."""
    doc = out.doc
    v = doc.vendor
    out.title = "Invoice"
    net = {l.number: l.net_price().quantize(Decimal("0.01")) for l in doc.lines}
    amounts = {l.number: money(l.shipped * net[l.number]) for l in doc.lines}
    total = sum(amounts.values(), Decimal(0)) + Decimal(doc.d("freight", "0"))
    per = doc.d("rows_per_page", 5)
    groups = chunks(doc.lines, per)
    n = len(groups)
    out.cells |= {"line_number", "internal_product_number", "vendor_item_number", "description",
                  "invoiced_quantity", "uom", "unit_price", "line_amount"}
    footer = f"file:///C:/Users/apclerk/AppData/Local/Temp/edipad-file{doc.d('doc_id')[-5:]}-1bf8.htm"
    for index, group in enumerate(groups, 1):
        pen, page = out.new_page(LETTER)
        pen.text(570, 30, f"Page {index} of {n}", 10, "tiro", align="r")
        y = 70
        if index == 1:
            pen.text(60, y, "Invoice", 13, "hebo")
            pen.band(60, y + 6, 560, y + 18, "", fill=GREY)
            pen.text(64, y + 16, "General Information", 9, "hebo")
            pen.text(64, y + 32, "Beginning Segment for Invoice:", 8, "hebo")
            pen.lines(72, y + 42, [f"Date : {fmt_date(doc.date, 'mdy')}", f"Invoice Number : {doc.d('doc_id')}",
                                   f"Date : {fmt_date(doc.d('po_date', doc.date), 'mdy')}",
                                   f"Purchase Order Number : {', '.join(doc.po or [])}"], 8)
            out.h("DOC_DATE", doc.date.isoformat(), page, "Beginning Segment for Invoice: Date")
            out.h("DOC_ID", doc.d("doc_id"), page, "Invoice Number :")
            out.h("PO_NUMBER", doc.po, page, "Purchase Order Number :")
            out.h("VENDOR_NAME", v.name, page, "Party to receive commercial invoice remittance:")
            out.h("DOC_TYPE", "Invoice", page, "Invoice")
            out.p2("ORDER_DATE", doc.d("po_date", doc.date).isoformat(), page, "Date (second)")
            pen.text(64, y + 98, "Party to receive commercial invoice remittance:", 8, "hebo")
            pen.lines(72, y + 108, [f"{v.printed} (D-U-N-S+4: 00000000000012)", "PO BOX 738841", "DALLAS, TX 75399"], 8)
            pen.text(330, y + 98, "Ship To:", 8, "hebo")
            pen.lines(340, y + 108, [f"{BUYER.extra['short']} (Assigned by Buyer or Buyer's Agent:",
                                     "6119350000SP.1)", *BUYER.address], 8)
            pen.text(64, y + 160, "Terms of Sale/Deferred Terms of Sale:", 8, "hebo")
            pen.lines(72, y + 170, ["Terms Type Code : Basic", "Terms Basis Date Code : Invoice Date",
                                    "Terms Discount Percent : 2", f"Terms Net Days : {doc.d('net_days', 60)}",
                                    "Description : Up to the discount date you receive 2.000 % discount"], 8)
            pen.text(64, y + 236, "Date/Time Reference", 8, "hebo")
            pen.text(72, y + 246, f"Shipped : {fmt_date(doc.d('ship_date', doc.date), 'mdy')}", 8)
            y += 270
            out.mark(page, "scribble", (320, y - 140, 470, y - 30), note="initials scribble")
        pen.band(60, y, 560, y + 12, "", fill=GREY)
        pen.text(64, y + 10, "Line Item Information" + (" (continued)" if index > 1 else ""), 9, "hebo")
        y += 28
        pen.text(64, y, "Line", 8, "hebo")
        pen.text(120, y, "Description", 8, "hebo")
        for x, label in [(380, "Quan"), (420, "UI"), (460, "Price($)"), (520, "Total($)")]:
            pen.text(x, y, label, 8, "hebo")
        y += 18
        for l in group:
            num = f"{l.number * 10:06d}"
            amt = amounts[l.number]
            amt_text = f"{amt.normalize():f}" if doc.d("trim_zeros", True) else f"{amt:.2f}"
            pen.text(64, y, num, 8)
            pen.lines(120, y, [f"Buyer's Part Number: {l.product}", f"Vendor's (Seller's) Part Number: {l.vendor_item}",
                               f"U.P.C. Consumer Package Code (1-5-5-1): {l.upc}"], 7.5, "hebo")
            pen.text(130, y + 34, "Line Item Description", 7.5, "hebo")
            pen.text(180, y + 44, l.description, 7.5)
            pen.text(380, y, q(l.shipped), 8)
            pen.text(420, y, l.uom, 8)
            pen.text(460, y, f"{net[l.number]:.2f}", 8)
            pen.text(520, y, amt_text, 8)
            out.row(cells(line_number=num, internal_product_number=l.product, vendor_item_number=l.vendor_item,
                          description=l.description, invoiced_quantity=l.shipped, uom=l.uom,
                          unit_price=f"{net[l.number]:.2f}", line_amount=amt), page)
            out.mark(page, "check", (396, y - 9, 410, y + 3), note="qty tick")
            y += 62
        if index == n:
            pen.band(60, y, 560, y + 12, "", fill=GREY)
            pen.text(64, y + 10, "Summary", 9, "hebo")
            pen.lines(72, y + 26, [f"Total Invoice Amount : {total}", f"Number of Line Items : {len(doc.lines)}",
                                   "Terms Discount Amount : " + str(money(total * Decimal('0.02')))], 8)
            out.h("TOTAL_AMOUNT", str(total), page, "Total Invoice Amount :")
            out.p2("LINE_COUNT", str(len(doc.lines)), page, "Number of Line Items :")
        pen.text(40, 770, footer, 9, "tiro")
        pen.text(570, 770, fmt_date(doc.date, "mdy"), 9, "tiro", align="r")
    out.p2("PAGE_COUNT", str(n), 1, "Page 1 of")


def inv_sales(out: Out):
    """Sales invoice billed through a buying group: 'Payable To' is not the vendor."""
    doc = out.doc
    v = doc.vendor
    group_party = v.extra.get("group", ("Buying Group", "", ""))
    out.title = "Sales Invoice"
    sub, freight, total = _invoice_totals(doc)
    pages = chunks(doc.lines, doc.d("rows_per_page", 34))
    n = len(pages)
    out.cells |= {"vendor_item_number", "description", "invoiced_quantity", "unit_price", "discount_percent",
                  "line_amount"}
    for index, group in enumerate(pages, 1):
        pen, page = out.new_page(doc.d("page_size", LETTER))
        pen.text(560, 50, "Sales Invoice", 17, "hebo", align="r")
        pen.text(560, 70, f"Page {index} of {n}", 8.5, align="r")
        pen.lines(40, 92, [v.printed, *v.address], 8.5)
        right = [f"Invoice Date:{fmt_date(doc.date, 'mmddyyyy')}", f"Customer Number:{doc.d('customer', 'C5672')}",
                 f"Store Number: {doc.d('store', '5672')}", f"Sales Order No:{doc.d('order_no')}"]
        for k, t in enumerate(right):
            pen.text(560, 92 + k * 10.5, t, 8.5, align="r")
        pen.rect(40, 130, 300, 190, 1.2)
        pen.text(44, 141, "Payable To:", 8.5, "hebo")
        pen.lines(44, 152, list(group_party[:2]), 8.5)
        pen.rect(40, 210, 300, 270, 1.2)
        pen.text(44, 221, "Bill To:", 8.5, "hebo")
        pen.lines(44, 232, [BUYER.extra["short"].title(), BUYER.address[0].title(), "", BUYER.address[1].title()], 8.5)
        pen.rect(320, 210, 580, 270, 1.2)
        pen.text(324, 221, "Ship To:", 8.5, "hebo")
        pen.lines(324, 232, [BUYER.extra["short"], BUYER.address[0], "", BUYER.address[1]], 8.5)
        heads = ["Member PO #:", "Vendor Code:", "Vendor Invoice #:", "Payment Terms:", "Terms Descrp.:", "Due Date:"]
        vals = [", ".join(doc.po or []) or doc.d("po_text", ""), doc.d("vendor_code", "V4150"), doc.d("doc_id"),
                "2PDUE10", "2% 60 net 61", fmt_date(doc.d("due", doc.date), "mmddyyyy")]
        for k, (a, b) in enumerate(zip(heads, vals)):
            pen.text(80 + k * 88, 284, a, 8, align="c")
            pen.text(80 + k * 88, 294, b, 8, align="c")
        # every page repeats the header block, so every page is evidence
        out.h("PO_NUMBER", doc.po, page, "Member PO #:")
        out.h("DOC_ID", doc.d("doc_id"), page, "Vendor Invoice #:")
        out.h("DOC_DATE", doc.date.isoformat(), page, "Invoice Date:")
        out.h("VENDOR_NAME", v.name, page, "letterhead (not Payable To)")
        out.h("DOC_TYPE", "Invoice", page, "Sales Invoice")
        if index == 1:
            out.p2("VENDOR_ORDER_NO", doc.d("order_no"), page, "Sales Order No:")
            out.p2("CUSTOMER_ACCOUNT_NO", doc.d("customer", "C5672"), page, "Customer Number:")
            out.p2("DUE_DATE", doc.d("due", doc.date).isoformat(), page, "Due Date:")
            out.p2("STORE_NO", doc.d("store", "5672"), page, "Store Number:")
            if doc.d("scribble", True):
                out.mark(page, "scribble", (200, 130, 330, 260), note="approval scribble")
        rows = []
        for l in group:
            rows.append([l.vendor_item, l.description, f"{l.shipped:.4f}", "$0.00000", f"{(l.discount or 0):.2f}",
                         f"${l.price:.5f}", f"${fmt_amount(l.amount(l.shipped))}"])
            out.row(cells(vendor_item_number=l.vendor_item, description=l.description, invoiced_quantity=l.shipped,
                          unit_price=f"{l.price:.5f}", discount_percent=f"{(l.discount or 0):.2f}",
                          line_amount=l.amount(l.shipped)), page)
        ty = 300
        pen.table(40, ty, [(54, "l"), (190, "l"), (60, "r"), (60, "r"), (50, "r"), (60, "r"), (66, "r")],
                  ["SKU Number", "Description", "Quantity", "List", "Discount%", "Cost", "Extension"],
                  rows, size=7.5, lead=12.4, grid=False, header_h=12)
        for k in range(len(group)):
            yy = ty + 12 + 12.4 * (k + 1)
            out.mark(page, "check", (296, yy - 9, 306, yy + 1), note="qty tick")
        if index == n:
            y = ty + 12 + 12.4 * len(group) + 24
            for k, (label, value) in enumerate([("Merchandise Total:", sub), ("Freight:", freight), ("Invoice Total:", total)]):
                pen.text(470, y + k * 13, label, 8.5, "hebo", align="r")
                pen.text(580, y + k * 13, f"${fmt_amount(value)}", 8.5, "hebo", align="r")
            out.h("TOTAL_AMOUNT", str(total), page, "Invoice Total:")
            out.p2("SUBTOTAL", str(sub), page, "Merchandise Total:")
            out.p2("FREIGHT_AMOUNT", str(freight), page, "Freight:")
    out.p2("PAGE_COUNT", str(n), 1, "Page 1 of")


def inv_grid(out: Out):
    """Lockbox invoice with boxed header grid and 2-line descriptions."""
    doc = out.doc
    v = doc.vendor
    out.title = "INVOICE"
    sub, freight, total = _invoice_totals(doc)
    pages = chunks(doc.lines, doc.d("rows_per_page", 22))
    n = len(pages)
    out.cells |= {"internal_product_number", "vendor_item_number", "description", "uom", "ordered_quantity",
                  "shipped_quantity", "backordered_quantity", "unit_price", "line_amount"}
    po_text = doc.d("po_text", ", ".join(doc.po or []))
    for index, group in enumerate(pages, 1):
        pen, page = out.new_page(LETTER)
        pen.text(60, 70, v.printed.split()[0].upper() + " & CO.", 12, "hebo")
        pen.text(250, 40, "REMIT TO:", 8, "hebo")
        pen.lines(250, 50, ["Lockbox", v.printed, "P.O. Box 531016", "Atlanta Pines, GA 30399-1016"], 7.5)
        pen.text(300, 120, "INVOICE", 22, align="c")
        pen.table(450, 24, [(66, "c"), (60, "c")], ["INVOICE NO.", "PAGE"],
                  [[doc.d("doc_id"), f"Page {index} of {n}"]], size=7.5, lead=12)
        pen.table(450, 54, [(126, "c")], ["INVOICE DATE"], [[fmt_date(doc.date, "mmddyyyy")]], size=7.5, lead=14)
        pen.table(450, 88, [(126, "c")], ["DUE DATE"], [[fmt_date(doc.d("due", doc.date), "mdy")]], size=7.5, lead=14)
        pen.text(40, 160, "SOLD TO:", 8, "hebo")
        pen.lines(90, 160, [BUYER.extra["short"], *BUYER.address], 7.5)
        pen.text(330, 160, "SHIP TO:", 8, "hebo")
        pen.lines(380, 160, [BUYER.extra["short"], *BUYER.address], 7.5)
        pen.table(40, 200, [(80, "c"), (100, "c"), (70, "c"), (110, "c"), (70, "c"), (100, "c")],
                  ["Customer\nP.O. Number", "Terms", "Order\nNumber", "Sales Rep", "Order Date", "Ordered By"],
                  [[po_text, "Net 30", doc.d("order_no"), "", fmt_date(doc.d("order_date", doc.date), "mdy"), ""]],
                  size=7, lead=11, header_h=18)
        pen.table(40, 234, [(80, "c"), (100, "c"), (180, "c"), (70, "c"), (100, "c")],
                  ["Ship Via", "PRO/Tracker Number", "Ship Terms", "Date Of\nShipment", "Bill of Lading Number"],
                  [[doc.d("carrier", "RIDGELINE"), doc.d("pro"), "PPD Prepaid", fmt_date(doc.d("ship_date", doc.date), "mdy"),
                    doc.d("bol")]], size=7, lead=11, header_h=18)
        if index == 1:
            out.h("PO_NUMBER", doc.po, page, "Customer P.O. Number")
            out.h("DOC_ID", doc.d("doc_id"), page, "INVOICE NO.")
            out.h("DOC_DATE", doc.date.isoformat(), page, "INVOICE DATE")
            out.h("VENDOR_NAME", v.name, page, "REMIT TO:")
            out.h("DOC_TYPE", "Invoice", page, "INVOICE")
            out.p2("VENDOR_ORDER_NO", doc.d("order_no"), page, "Order Number")
            out.p2("BOL_NUMBER", doc.d("bol"), page, "Bill of Lading Number")
            out.p2("TRACKING_NUMBER", doc.d("pro"), page, "PRO/Tracker Number")
            out.mark(page, "scribble", (90, 60, 250, 200), note="approval scribble across sold-to")
        cols = [(64, "l"), (62, "l"), (150, "l"), (24, "c"), (40, "r"), (40, "r"), (40, "r"), (40, "r"), (32, "r"), (48, "r")]
        pen.table(40, 268, cols, ["Customer\nRef. Item Number", "Item Number", "Description", "U/\nM", "Qty\nOrdered",
                                  "Qty\nShipped", "Qty Back\nOrdered", "Qty\nCancelled", "Unit\nPrice", "Extended\nAmount"],
                  [], size=6.8, header_h=20, header_fill=GREY)
        y = 300
        for l in group:
            ref = l.product if doc.d("ref_every", 3) and l.number % doc.d("ref_every", 3) else ""
            amt = l.amount(l.shipped)
            row = [ref, l.vendor_item, l.description, l.uom, q(l.ordered), q(l.shipped),
                   q(l.backordered) if l.backordered else "", "", f"{l.price:.2f}", fmt_amount(amt)]
            x = 40
            for (w, al), value in zip(cols, row):
                pen._cell(x, w, al, y, value, 7, "helv")
                x += w
            pen.text(171, y + 9, l.vendor_item.split("-")[0][-4:] if l.number % 2 else "TRI", 6.5)
            out.row(cells(internal_product_number=ref, vendor_item_number=l.vendor_item, description=l.description,
                          uom=l.uom, ordered_quantity=l.ordered, shipped_quantity=l.shipped,
                          backordered_quantity=l.backordered if l.backordered else None,
                          unit_price=f"{l.price:.2f}", line_amount=amt), page)
            out.mark(page, "check", (446, y - 9, 458, y + 2), note="qty tick")
            y += 20
        if index == n:
            for k, (label, value) in enumerate([("Sub Total", sub), ("Freight", freight), ("Sales Tax", Decimal(0)),
                                                ("Total Invoice", total)]):
                pen.text(480, y + 16 + k * 12, label, 8, "hebo", align="r")
                pen.text(578, y + 16 + k * 12, fmt_amount(value), 8, "hebo", align="r")
            out.h("TOTAL_AMOUNT", str(total), page, "Total Invoice")
            out.p2("SUBTOTAL", str(sub), page, "Sub Total")
        else:
            pen.text(578, 760, "CONTINUED ON NEXT PAGE", 7.5, "hebo", align="r")
    out.p2("PAGE_COUNT", str(n), 1, "PAGE")


def inv_modern(out: Out):
    """European A4 invoice / credit note: EUR currency, decimal comma, grouped multi-PO lines."""
    doc = out.doc
    v = doc.vendor
    credit = doc.d("credit", False)
    out.title = "CREDIT NOTE" if credit else "RECHNUNG / INVOICE"
    sign = Decimal(-1) if credit else Decimal(1)
    currency = doc.d("currency", "EUR")
    style = doc.d("amount_style", "eu")
    groups = doc.d("po_groups") or [(doc.po[0] if doc.po else "", doc.lines)]
    out.cells |= {"line_number", "vendor_item_number", "description", "invoiced_quantity", "uom",
                  "unit_price", "discount_percent", "line_amount", "currency"}
    pen, page = out.new_page(doc.d("page_size", (595, 842)))
    pen.text(40, 60, v.printed, 13, "hebo")
    pen.text(40, 74, " · ".join(v.address) + f" · Tel {v.phone}", 7)
    pen.text(40, 120, f"{BUYER.printed}", 8.5, "hebo")
    pen.lines(40, 131, [BUYER.address[0], BUYER.address[1], "USA"], 8.5)
    pen.text(40, 200, out.title, 15, "hebo")
    meta = [("Invoice no.:" if not credit else "Credit note no.:", doc.d("doc_id")),
            ("Invoice date:", fmt_date(doc.date, doc.d("date_fmt", "dd.mm.yyyy"))),
            ("Customer no.:", doc.d("customer", "D-20714")),
            ("Your order no.:", ", ".join(doc.po or []) if len(groups) == 1 else "see positions"),
            ("Our order no.:", doc.d("order_no")),
            ("Delivery note:", doc.d("delivery"))]
    if credit:
        meta.append(("Reference invoice:", doc.d("ref_invoice")))
    for k, (a, b) in enumerate(meta):
        pen.text(360, 110 + k * 12, a, 8)
        pen.text(450, 110 + k * 12, b or "", 8, "hebo")
    out.h("DOC_ID", doc.d("doc_id"), page, meta[0][0])
    out.h("DOC_DATE", doc.date.isoformat(), page, "Invoice date:")
    out.h("PO_NUMBER", doc.po, page, "Your order no.:" if len(groups) == 1 else "Your order no. (per position group)")
    out.h("VENDOR_NAME", v.name, page, "letterhead")
    out.h("DOC_TYPE", "Invoice", page, out.title)
    out.p2("CURRENCY", currency, page, f"Amount {currency}")
    out.p2("VENDOR_ORDER_NO", doc.d("order_no"), page, "Our order no.:")
    cols = [(30, "c"), (66, "l"), (180, "l"), (44, "r"), (30, "c"), (60, "r"), (40, "r"), (66, "r")]
    y = pen.table(40, 230, cols, ["Pos", "Article", "Description", "Qty", "Unit", f"Price {currency}", "Disc. %",
                                  f"Amount {currency}"], [], size=7.5, header_h=16)
    pos = 0
    net = Decimal(0)
    for po, lines in groups:
        if len(groups) > 1:
            y += 16
            pen.text(44, y - 3, f"Your order no. {po}", 8, "hebo")
            out.p2(f"PO_GROUP_{po}", po, page, "Your order no.")
        for l in lines:
            pos += 10
            amt = sign * l.amount(l.shipped)
            net += amt
            row = [str(pos), l.vendor_item, l.description, q(l.shipped), l.uom, fmt_amount(l.price, style, 4),
                   fmt_amount(l.discount, style) if l.discount else "", fmt_amount(amt, style)]
            y += 13
            x = 40
            for (w, al), value in zip(cols, row):
                pen._cell(x, w, al, y - 3, value, 7.5, "helv")
                x += w
            out.row(cells(line_number=pos, vendor_item_number=l.vendor_item, description=l.description,
                          invoiced_quantity=l.shipped, uom=l.uom, unit_price=f"{l.price:.4f}",
                          discount_percent=l.discount, line_amount=amt, currency=currency), page)
    y += 30
    pen.line(380, y - 12, 556, y - 12, 0.6)
    for k, (label, value) in enumerate([("Net amount", net), ("VAT 0 % (export delivery)", Decimal(0)),
                                        (f"Total {currency}", net)]):
        pen.text(450, y + k * 13, label, 8.5, "hebo" if k == 2 else "helv", align="r")
        pen.text(556, y + k * 13, fmt_amount(value, style), 8.5, "hebo" if k == 2 else "helv", align="r")
    out.h("TOTAL_AMOUNT", str(net), page, f"Total {currency}")
    pen.text(40, 780, f"Payment terms: 30 days net. Bank: Fictional Landesbank · IBAN DE00 0000 0000 0000 0000 00", 6.5)
    out.p2("PAGE_COUNT", "1", page, "single page")


# ---------------------------------------------------------------------------
# Packing lists
# ---------------------------------------------------------------------------

def pack_summary(out: Out):
    doc = out.doc
    v = doc.vendor
    out.title = "PACKING LIST BY ITEM"
    pen, page = out.new_page(LETTER)
    pen.lines(250, 30, [f"Tel :  {v.phone}", f"Fax :  {v.phone[:-1]}8", f"Email : sales@{v.key}.example"], 7.5)
    pen.text(560, 60, "Page : 1", 8.5, align="r")
    pen.text(250, 100, "PACKING LIST BY ITEM", 16, "hebo", align="c")
    pen.text(250, 120, "In Summary", 13, "hebo", align="c")
    pen.text(40, 150, "Ship-To Code :", 8, "hebo")
    pen.text(120, 150, "001273762", 8)
    pen.text(40, 168, "Ship", 8, "hebo")
    pen.lines(70, 176, [BUYER.extra["short"], *BUYER.address], 8)
    info = [("Sales Order No.", doc.d("order_no")), ("Customer PO No.", ", ".join(doc.po or [])),
            ("Shipment No.", doc.d("shipment")), ("Posting Date", fmt_date(doc.date, "mdy")),
            ("Ship Via", doc.d("ship_via", "PICKUP")), ("Service", "GROUND")]
    for k, (a, b) in enumerate(info):
        pen.text(260, 168 + k * 11, a, 8, "hebo")
        pen.text(370, 168 + k * 11, b, 8)
    out.h("PO_NUMBER", doc.po, page, "Customer PO No.")
    out.h("SHIPMENT_NO", doc.d("shipment"), page, "Shipment No.")
    out.h("DOC_DATE", doc.date.isoformat(), page, "Posting Date")
    out.h("VENDOR_NAME", v.name, page, "letterhead contact block")
    out.h("DOC_TYPE", "Packing List", page, "PACKING LIST BY ITEM")
    out.p2("SALES_ORDER_NO", doc.d("order_no"), page, "Sales Order No.")
    y = 250
    pen.text(40, y, "Cust. Item No.", 8, "hebo")
    pen.text(110, y, "Item No.", 8, "hebo")
    pen.text(180, y, "Description", 8, "hebo")
    pen.text(450, y, "Qty Shipped", 8, "hebo", align="r")
    pen.text(560, y - 10, "Gross Wgt", 8, "hebo", align="r")
    pen.text(560, y, "(Lbs)", 8, "hebo", align="r")
    pen.line(30, y + 4, 580, y + 4, 0.8)
    y += 16
    for l in doc.lines:
        if l.number == doc.d("cust_item_line", 9):
            pen.text(40, y, l.product, 7.5)
        pen.text(110, y, l.vendor_item, 7.5)
        pen.text(180, y, l.description, 7.5)
        pen.text(440, y, q(l.shipped), 7.5, align="r")
        pen.text(560, y, f"{l.weight:.2f}", 7.5, align="r")
        if l.shipped:
            out.mark(page, "circle", (418, y - 10, 452, y + 3), note="shipped qty circled")
        y += 12.4
    w = sum((l.weight for l in doc.lines), Decimal(0))
    pen.text(60, y + 30, f"Total Packages Count :  {doc.d('packages', 38)}", 9, "hebo")
    pen.text(260, y + 30, f"Total Packages Gross Weight (lbs):   {w:.2f}", 9, "hebo")
    pen.text(60, y + 46, "Total Pallets Count :  1", 9, "hebo")
    pen.text(260, y + 66, f"TOTAL GROSS WEIGHT FOR THIS SHIPMENT :   {w + 40:.2f}", 10, "hebo")
    pen.text(80, y + 84, "ANY SHORTAGE MUST BE REPORTED WITHIN FIVE DAYS OF RECEIPT", 8)
    out.p2("TOTAL_WEIGHT", f"{w + 40:.2f}", page, "TOTAL GROSS WEIGHT FOR THIS SHIPMENT")
    out.mark(page, "hand", (420, min(y + 6, 700), 560, min(y + 40, 740)), fmt_date(doc.d("received", doc.date), "mdyy"),
             note="received date")
    out.mark(page, "hand", (430, min(y + 40, 740), 560, min(y + 76, 776)), doc.d("receiver", "Gustavo"), note="receiver")


def pack_lots(out: Out):
    doc = out.doc
    v = doc.vendor
    dc = v.extra.get("dc", (v.printed, *v.address))
    out.title = "PACKING LIST"
    per = doc.d("rows_per_page", 4)
    groups = chunks(doc.lines, per)
    n = len(groups)
    for index, group in enumerate(groups, 1):
        pen, page = out.new_page(LETTER)
        pen.text(30, 44, "PACKING LIST", 13, "hebo")
        pen.text(300, 50, v.printed.split()[0], 18, "hebo", align="c")
        pen.barcode(410, 26, doc.d("shipment"), height=26, unit=0.55)
        pen.text(580, 80, f"Date  {fmt_date(doc.date, 'mmddyyyy')}", 8.5, align="r")
        pen.text(580, 92, f"Page {index} of  {n}", 8.5, align="r")
        if index == 1:
            pen.text(30, 140, "Ship From", 10, "hebo")
            pen.lines(30, 152, [*dc, "USA"], 8)
            pen.text(360, 140, "Ship To", 10, "hebo")
            pen.lines(360, 152, [BUYER.extra["short"], "", *BUYER.address, "USA"], 8)
            for k, (a, b) in enumerate([("Delivery Number:", doc.d("shipment")), ("Our Order No:", doc.d("order_no")),
                                        ("Incoterms:", "DAP")]):
                pen.text(30, 214 + k * 11, a, 8, "hebo")
                pen.text(110, 214 + k * 11, b, 8)
            for k, (a, b) in enumerate([("Carrier:", doc.d("carrier", "Western Motor Freight")),
                                        ("Purchaser's Ref:", ", ".join(doc.po or [])), ("Pro#:", doc.d("pro"))]):
                pen.text(360, 214 + k * 11, a, 8, "hebo")
                pen.text(440, 214 + k * 11, b, 8)
            out.h("PO_NUMBER", doc.po, page, "Purchaser's Ref:")
            out.h("SHIPMENT_NO", doc.d("shipment"), page, "Delivery Number:")
            out.h("DOC_DATE", doc.date.isoformat(), page, "Date")
            out.h("VENDOR_NAME", v.name, page, "logo / Ship From")
            out.h("DOC_TYPE", "Packing List", page, "PACKING LIST")
            out.p2("VENDOR_ORDER_NO", doc.d("order_no"), page, "Our Order No:")
            out.p2("PRO_NUMBER", doc.d("pro"), page, "Pro#:")
            out.p2("INCOTERMS", "DAP", page, "Incoterms:")
            out.p2("BARCODE_VALUE", doc.d("shipment"), page, "barcode")
            out.mark(page, "hand", (210, 160, 300, 190), "14 Pallets", note="pallet count")
            out.mark(page, "scribble", (230, 200, 300, 250), note="initials")
            ty = 270
        else:
            ty = 120
        pen.rect(30, ty, 582, ty + 40, 0, fill=GREY)
        for x, label in [(40, "Material"), (100, "Qty\nShipped   UOM"), (230, "Item Description\nYour Item #\nLot Number"),
                         (430, "Net\nWeight\nLBS/KGS"), (520, "Gross\nWeight\nLBS/KGS")]:
            pen.lines(x, ty + 10, label.split("\n"), 7.5, "hebo")
        y = ty + 54
        for l in group:
            pen.text(30, y, l.vendor_item, 8)
            pen.lines(200, y, [l.description, f"Your Item#: {l.product}"], 8)
            y += 24
            lots = 3 if l.number % 3 == 1 else 1
            for k in range(lots):
                part = (l.shipped / lots).to_integral_value() if k < lots - 1 else l.shipped - (l.shipped / lots).to_integral_value() * (lots - 1)
                pen.text(150, y, f"{q(part)} {l.uom}", 8, align="r")
                pen.text(200, y, f"Lot No.:  {l.lot[:-1]}{k}", 8)
                pen.text(500, y, f"{(l.weight / lots):.1f}LB", 8, align="r")
                y += 12
            pen.text(150, y, f"{q(l.shipped)} {l.uom}", 8, "hebo", align="r")
            out.mark(page, "circle", (112, y - 10, 156, y + 3), note="pack qty circled")
            pen.text(200, y, f"Pack Qty:  {q(l.shipped)}", 8, "hebo")
            y += 20
    out.p2("PAGE_COUNT", str(n), 1, "Page")


def pack_landscape(out: Out):
    """Global logistics packing list: A4 landscape, European dates, dangerous-goods notes page."""
    doc = out.doc
    v = doc.vendor
    lg = v.extra.get("logistics", (v.printed, ""))
    out.title = "PACKING LIST"
    groups = chunks(doc.lines, doc.d("rows_per_page", 6))
    n = len(groups) + 1
    for index, group in enumerate(groups + [None], 1):
        pen, page = out.new_page(A4_LAND)
        pen.text(60, 50, v.printed.split()[0], 14, "hebo")
        pen.lines(150, 40, list(lg), 8)
        pen.text(400, 52, "PACKING LIST", 16, "hebo")
        pen.text(420, 66, f"Shipment No : {doc.d('shipment')}", 9, "hebo")
        pen.barcode(620, 30, doc.d("shipment")[-9:], height=26, unit=0.6)
        pen.text(800, 575, f"Page {index} of {n}", 8, align="r")
        pen.text(820, 300, f"Printed on : {fmt_date(doc.date, 'dd.mm.yyyy')} 16:26", 6.5)
        if index == 1:
            pen.text(40, 100, "Ship From", 8, "hebo")
            pen.lines(40, 110, [f"{v.printed} c/o DSV Ridgeview", *v.address], 7.5)
            pen.text(230, 100, "Ship-to address:", 8, "hebo")
            pen.lines(230, 110, [BUYER.extra["short"], *BUYER.address], 7.5)
            pen.text(420, 100, "Carrier :  133353", 8, "hebo")
            pen.lines(420, 110, [CARRIERS["ridgeline"].printed, *CARRIERS["ridgeline"].address], 7.5)
            pen.text(620, 100, "Sold-to address:", 8, "hebo")
            pen.lines(620, 110, [BUYER.extra["short"], *BUYER.address], 7.5)
            info = [("Order Number :", doc.d("order_no")), ("Cust. PO Number :", ", ".join(doc.po or [])),
                    ("Contact :", "Customer Service NA"), ("Pro Number :", doc.d("pro")), ("Bill of Lading :", doc.d("bol"))]
            for k, (a, b) in enumerate(info):
                pen.text(40, 160 + k * 11, a, 8, "hebo")
                pen.text(130, 160 + k * 11, b, 8)
            for k, (a, b) in enumerate([("Incoterms :", "DAP"), ("Shipping type :", "commuter LTL"),
                                        ("Unloading point :", ""), ("Ship to acc. :", "160300")]):
                pen.text(300, 160 + k * 11, a, 8, "hebo")
                pen.text(380, 160 + k * 11, b, 8)
            pen.text(560, 160, "Pl. goods issue date :", 8, "hebo")
            pen.text(680, 160, fmt_date(doc.date, "dd.mm.yyyy"), 8)
            pen.text(560, 171, "Delivery date :", 8, "hebo")
            pen.text(680, 171, f"{fmt_date(doc.d('delivery', doc.date), 'dd.mm.yyyy')} 15:33", 8)
            out.h("PO_NUMBER", doc.po, page, "Cust. PO Number :")
            out.h("SHIPMENT_NO", doc.d("shipment"), page, "Shipment No :")
            out.h("DOC_DATE", doc.date.isoformat(), page, "Pl. goods issue date :")
            out.h("VENDOR_NAME", v.name, page, "logo / Ship From")
            out.h("DOC_TYPE", "Packing List", page, "PACKING LIST")
            out.p2("VENDOR_ORDER_NO", doc.d("order_no"), page, "Order Number :")
            out.p2("PRO_NUMBER", doc.d("pro"), page, "Pro Number :")
            out.p2("BOL_NUMBER", doc.d("bol"), page, "Bill of Lading :")
            out.mark(page, "hand", (560, 20, 760, 60), f"{fmt_date(doc.d('received', doc.date), 'mdyy')}  JO", note="receipt initials")
            ty = 222
        else:
            ty = 100
        if group is None:
            pen.text(40, ty, "Ship-to:  " + BUYER.extra["short"], 9)
            notes = ["notes delivery , storage/transport ******** -20 C - 50 C : Advices for storage Keep from freezing.",
                     "notes delivery , storage/transport ******** 15 C - 30 C : Keep in a cool, well ventilated area.",
                     "notes delivery , storage/transport ******** 5 C - 50 C : No notes for transport."]
            for k, t in enumerate(notes):
                pen.rect(40, ty + 14 + k * 24, 800, ty + 38 + k * 24, 0.5)
                pen.text(50, ty + 30 + k * 24, f"{(k + 2) * 10}", 7.5)
                pen.text(90, ty + 30 + k * 24, t, 7.5)
            pen.rect(40, ty + 110, 400, ty + 170, 0.8)
            pen.text(46, ty + 124, "UN1133, Adhesives, CLASS 3, PG II, limited quantity", 8.5, "hebo")
            pen.text(46, ty + 138, f"Article : {doc.lines[0].vendor_item}    {doc.lines[0].description}", 8)
            pen.text(46, ty + 150, "Quantity : 9     kind of packaging : Case", 8)
            continue
        cols = [(30, "l"), (170, "l"), (80, "l"), (70, "c"), (80, "l"), (90, "l"), (110, "l"), (80, "r"), (80, "r")]
        rows = []
        for l in group:
            rows.append([str(l.number * 10), l.description[:32], l.vendor_item, f"{q(l.shipped)} CON",
                         l.upc[1:], f"{max(1, int(l.shipped) // 12)} CAE", "HU: 2083380700" + l.lot[-6:],
                         f"{l.weight:.3f} KG", f"{(l.weight * Decimal('1.1')):.3f} KG"])
        pen.table(30, ty, cols, ["ITEM", "ARTICLE DESCRIPTION", "ARTICLE N°\nCUSTOMER N°", "QUANTITY", "GTIN",
                                 "QTY / PACK", "BATCH(ES) & QUANTITY", "NET WEIGHT", "GROSS WEIGHT"],
                  rows, size=7, lead=36, header_h=20)
        for k, l in enumerate(group):
            yy = ty + 20 + 36 * (k + 1) - 3
            pen.text(232, yy + 10, l.product, 7)
            out.mark(page, "circle", (318, yy - 10, 370, yy + 3), note="qty circled")
        pen.text(40, 560, "By order and on account of", 7)
        pen.text(40, 572, f"{v.printed}  {', '.join(v.address)}  UNITED STATES OF AMERICA   VAT", 7)
    out.p2("PAGE_COUNT", str(n), 1, "Page")


def pack_dotmatrix(out: Out):
    doc = out.doc
    v = doc.vendor
    out.title = "Order Packing List"
    po = ", ".join(doc.po or [])
    groups = chunks(doc.lines, doc.d("rows_per_page", 20))
    for index, group in enumerate(groups, 1):
        pen, page = out.new_page(LETTER_LAND)
        F = "cour"
        pen.text(40, 40, v.printed.upper()[:28], 7.5, F)
        pen.lines(40, 50, [a.upper() for a in v.address], 7.5, F)
        pen.text(330, 40, "Order Packing List", 8, F)
        pen.lines(330, 56, [f"Trading Partner# {doc.d('partner', '00025')}", f"Carrier......... {doc.d('carrier', 'OLD DOMINION')}",
                            f"BOL#............ {doc.d('bol')}", f"PRO#............ {doc.d('pro')}", f"PO#............. {po}"],
                  7.5, F, lead=9)
        pen.text(560, 40, f"Shipment No.... {doc.d('shipment')}", 7.5, F)
        pen.text(720, 40, f"Page    {index}", 7.5, F)
        pen.lines(560, 92, ["Total Pallets:    2", f"Total Cartons:  {doc.d('cartons', 658)}", "Total Weight:  2,312"], 7.5, F, lead=9)
        pen.lines(40, 110, ["Bill To:", BUYER.extra["short"], *BUYER.address], 7.5, F, lead=9)
        pen.lines(200, 110, ["Ship To:", BUYER.extra["short"], *BUYER.address], 7.5, F, lead=9)
        pen.text(40, 160, f"Dist. Center No.         Store No.  {doc.d('store', '5672')}", 7.5, F)
        pen.text(40, 172, f"Order Date   {fmt_date(doc.d('order_date', doc.date), 'mdy')}   Ship Date  "
                          f"{fmt_date(doc.date, 'mdy')}   Cancel Date            Delivery Date", 7.5, F)
        if index == 1:
            out.h("PO_NUMBER", doc.po, page, "PO#.............")
            out.h("SHIPMENT_NO", doc.d("shipment"), page, "Shipment No....")
            out.h("DOC_DATE", doc.date.isoformat(), page, "Ship Date")
            out.h("VENDOR_NAME", v.name, page, "letterhead")
            out.h("DOC_TYPE", "Packing List", page, "Order Packing List")
            out.p2("TRADING_PARTNER_NO", doc.d("partner", "00025"), page, "Trading Partner#")
            out.p2("BOL_NUMBER", doc.d("bol"), page, "BOL#")
            out.p2("PRO_NUMBER", doc.d("pro"), page, "PRO#")
            out.p2("TOTAL_CARTONS", str(doc.d("cartons", 658)), page, "Total Cartons:")
            out.mark(page, "hand", (640, 140, 760, 210), f"Jakob\n{fmt_date(doc.d('received', doc.date), 'mdyy')}", angle=-90,
                     note="receiver signature")
        pen.text(40, 196, "Qty Ordered  Qty Packed  Item No./Cust. Item#   Description                       UM        Order No.", 7.5, F)
        y = 210
        for l in group:
            pen.text(40, y, f"{l.ordered:>10.2f}  {l.shipped:>10.2f}  {l.vendor_item:<8}", 7.5, F)
            pen.text(178, y + 8, f"{l.product}", 7.5, F)
            pen.text(262, y, f"{l.description[:32]:<33} EA        {po}", 7.5, F)
            out.mark(page, "circle", (100, y - 9, 140, y + 3), note="packed qty circled")
            y += 18
    out.p2("PAGE_COUNT", str(len(groups)), 1, "Page")


def pack_slip(out: Out):
    """'PACKING SLIP' alias of Packing List; PO printed as 'PO #:'."""
    doc = out.doc
    v = doc.vendor
    out.title = "PACKING SLIP"
    groups = chunks(doc.lines, doc.d("rows_per_page", 18))
    po_text = doc.d("po_text", ", ".join(doc.po or []))
    for index, group in enumerate(groups, 1):
        pen, page = out.new_page(LETTER)
        pen.lines(40, 40, [v.printed, *v.address], 8.5)
        pen.text(300, 48, "PACKING SLIP", 15, "hebo", align="c")
        pen.text(580, 40, f"{fmt_date(doc.date, 'mmddyyyy')} 23:24:59", 7.5, align="r")
        pen.text(580, 50, f"Page {index}", 8, "hebo", align="r")
        pen.text(450, 82, "Wh/Co/Div", 7.5)
        pen.text(462, 92, "6460", 7.5)
        pen.rect(40, 100, 580, 210, 0.6)
        pen.text(44, 110, "Ship To:", 8)
        pen.lines(90, 110, [BUYER.extra["short"], *BUYER.address, "UNITED STATES"], 8)
        pen.text(330, 110, "Sold To:", 8)
        pen.lines(372, 110, [BUYER.extra["short"], *BUYER.address, "UNITED STATES"], 8)
        left = [("PO #:", po_text), ("Customer #", ": 66400015"), ("Store #", ":"), ("Dept", ":"), ("Pkt Nbr", f": {doc.d('shipment')}")]
        mid = [("Order Date", f": {fmt_date(doc.d('order_date', doc.date), 'mdy')}"), ("Ship Date", f": {fmt_date(doc.date, 'mdy')}"),
               ("Cancel Date", ":"), ("Order Nbr", f": {doc.d('order_no')}"), ("Carrier", f": {doc.d('carrier', 'RIDGELINE')}")]
        right = [("Pkt Ctl#", f": {doc.d('shipment')}"), ("# of Ctns", ": 346"), ("Weight", ": 7,239.70"), ("Pallets", ": 12")]
        for k, (a, b) in enumerate(left):
            pen.text(44, 160 + k * 10, a, 7.5)
            pen.text(110, 160 + k * 10, b if a != "PO #:" else f": {b}", 7.5)
        for k, (a, b) in enumerate(mid):
            pen.text(200, 160 + k * 10, a, 7.5)
            pen.text(260, 160 + k * 10, b, 7.5)
        for k, (a, b) in enumerate(right):
            pen.text(420, 150 + k * 10, a, 7.5)
            pen.text(480, 150 + k * 10, b, 7.5)
        if index == 1:
            out.h("PO_NUMBER", doc.po, page, "PO #:")
            out.h("SHIPMENT_NO", doc.d("shipment"), page, "Pkt Ctl#")
            out.h("DOC_DATE", doc.date.isoformat(), page, "Ship Date")
            out.h("VENDOR_NAME", v.name, page, "letterhead")
            out.h("DOC_TYPE", "Packing List", page, "PACKING SLIP")
            out.p2("VENDOR_ORDER_NO", doc.d("order_no"), page, "Order Nbr")
            out.p2("TOTAL_CARTONS", "346", page, "# of Ctns")
            out.mark(page, "hand", (160, 30, 260, 80), f"L.R.\n{fmt_date(doc.d('received', doc.date), 'mmddyy')}", angle=6,
                     note="receiver initials and date")
        pen.table(40, 212, [(110, "l"), (180, "l"), (40, "c"), (70, "r"), (70, "r"), (70, "r")],
                  ["SKU", "SKU DESCRIPTION", "UM", "QTY\nORDERED", "QTY\nSHIPPED", "QTY\nBKORD"], [],
                  size=7.5, header_h=20, header_fill=None)
        y = 250
        for l in group:
            pen.text(44, y, l.vendor_item, 8)
            pen.text(48, y + 9, f"CSKU: {l.product[-4:]}", 7)
            pen.text(152, y, l.description, 8)
            pen.text(350, y, "EA", 8, align="c")
            pen.text(436, y, q(l.ordered), 8, align="r")
            pen.text(506, y, q(l.shipped), 8, align="r")
            pen.text(576, y, q(l.backordered) if l.backordered else "", 8, align="r")
            out.mark(page, "circle", (476, y - 11, 512, y + 4), note="shipped circled")
            y += 26
        pen.text(40, 770, f"{fmt_date(doc.date, 'mon-dd-yyyy')} 11:23 PM_5301561100_{doc.d('shipment')}", 6.5)
    out.p2("PAGE_COUNT", str(len(groups)), 1, "Page")


# ---------------------------------------------------------------------------
# Bills of lading
# ---------------------------------------------------------------------------

def bol_vics(out: Out):
    """Standard straight bill of lading with customer order table (multi-PO)."""
    doc = out.doc
    v = doc.vendor
    out.title = "BILL OF LADING"
    F = doc.d("fill_font", "helv")
    pen, page = out.new_page(doc.d("page_size", LETTER))
    pen.rect(30, 30, 582, 760, 1)
    pen.text(36, 44, "Date:", 7)
    pen.text(66, 44, fmt_date(doc.date, doc.d("date_fmt", "mdy")), 9, F)
    pen.text(306, 46, "BILL OF LADING", 14, "hebo", align="c")
    pen.text(500, 44, "Page 1 of 1", 9)
    pen.band(30, 52, 300, 61, "SHIP FROM", 6.5)
    pen.lines(36, 72, ["Name:", "Address:", "City/State/Zip:", "SID#:"], 7.5, lead=11)
    pen.lines(110, 72, [v.printed.upper(), v.address[0].upper(), v.address[1].upper(), ""], 8, F, lead=11)
    pen.band(30, 118, 300, 127, "SHIP TO", 6.5)
    pen.lines(36, 138, ["Name:", "Address:", "City/State/Zip:", "CID#:"], 7.5, lead=11)
    pen.lines(110, 138, [BUYER.extra["short"], BUYER.address[0], BUYER.address[1], ""], 8, F, lead=11)
    pen.band(30, 184, 300, 193, "THIRD PARTY FREIGHT CHARGES BILL TO:", 6.5)
    pen.lines(36, 204, ["Name:", "Address:", "City/State/Zip:", "SPECIAL INSTRUCTIONS:"], 7.5, lead=11)
    pen.text(40, 250, doc.d("instructions", f"EMAIL {BUYER.extra['email'].upper()}"), 7, F)
    pen.text(310, 70, "Bill of Lading Number:", 8, "hebo")
    pen.text(420, 70, doc.d("bol"), 9, F)
    if doc.d("barcodes", True):
        pen.barcode(340, 76, doc.d("bol")[-12:], height=20, unit=0.5)
    carrier = doc.d("carrier_party", CARRIERS["keystone"])
    pen.lines(310, 120, ["CARRIER NAME:", "Trailer number:", "Seal number(s):", "SCAC:", "Pro number:"], 7.5, "hebo", lead=11)
    pen.lines(390, 120, [carrier.printed, doc.d("trailer", ""), doc.d("seal", ""), carrier.extra.get("scac", ""),
                         doc.d("pro", "")], 8, F, lead=11)
    if doc.d("barcodes", True) and doc.d("pro"):
        pen.barcode(340, 178, doc.d("pro"), height=18, unit=0.5)
    pen.text(310, 222, "Freight Charge Terms: (freight charges are prepaid unless marked otherwise)", 6.5, "hebo")
    pen.text(310, 236, "Prepaid  X        Collect ____       3rd Party ____", 7.5)
    pen.checkbox(310, 252, doc.d("master", False))
    pen.text(322, 252, "Master Bill of Lading: with attached underlying Bills of Lading", 6.5)
    pen.band(30, 262, 582, 272, "CUSTOMER ORDER INFORMATION", 6.5)
    orders = doc.d("orders") or [(p, 38, 358) for p in (doc.po or [])]
    rows = [[o, str(pk), str(wt), "Y      N", ""] for o, pk, wt in orders]
    rows += [["", "", "", "Y      N", ""]] * max(0, 7 - len(rows))
    end = pen.table(30, 272, [(150, "l"), (50, "c"), (60, "c"), (70, "c"), (222, "l")],
                    ["CUSTOMER ORDER NUMBER", "# PKGS", "WEIGHT", "PALLET/SLIP", "ADDITIONAL SHIPPER INFO"],
                    rows, size=8, lead=12, font=F)
    tot_pk = sum(o[1] for o in orders)
    tot_wt = sum(o[2] for o in orders)
    pen.text(36, end + 10, "GRAND TOTAL", 8, "hebo")
    pen.text(205, end + 10, str(tot_pk), 8, F, align="c")
    pen.text(260, end + 10, str(tot_wt), 8, F, align="c")
    pen.band(30, end + 14, 582, end + 24, "CARRIER INFORMATION", 6.5)
    cy = pen.table(30, end + 24, [(30, "c"), (40, "c"), (30, "c"), (40, "c"), (50, "c"), (30, "c"), (232, "l"), (60, "c"), (40, "c")],
                   ["QTY", "TYPE", "QTY", "TYPE", "WEIGHT", "H.M.", "COMMODITY DESCRIPTION", "NMFC #", "CLASS"],
                   [[str(doc.d("pallets", 1)), "PLT", str(tot_pk), "CTN", str(tot_wt), "", doc.d("commodity", "HAND TOOLS"),
                     "186620", "70"], ["", "", "", "", "", "", f"{len(orders)} PO'S ON {doc.d('pallets', 1)} PALLETS" if len(orders) > 1 else "", "", ""],
                    ["", "", "", "", "", "", "", "", ""]], size=8, lead=13, font=F)
    pen.text(300, cy + 14, "GRAND TOTAL", 9, "hebo", align="c")
    pen.lines(36, cy + 34, ["NOTE  Liability Limitation for loss or damage in this shipment may be applicable. "
                            "See 49 U.S.C. 14706(c)(1)(A) and (B).",
                            "RECEIVED, subject to individually determined rates or contracts that have been agreed upon in "
                            "writing between the carrier and shipper."], 6)
    pen.rect(30, cy + 60, 582, cy + 110, 0.6)
    pen.text(36, cy + 70, "SHIPPER SIGNATURE / DATE", 7.5, "hebo")
    pen.text(400, cy + 70, "CARRIER SIGNATURE / PICKUP DATE", 7.5, "hebo")
    out.h("PO_NUMBER", doc.po, page, "CUSTOMER ORDER NUMBER")
    out.h("BOL_NUMBER", doc.d("bol"), page, "Bill of Lading Number:")
    out.h("DOC_DATE", doc.date.isoformat(), page, "Date:")
    out.h("VENDOR_NAME", v.name, page, "SHIP FROM Name:")
    out.h("DOC_TYPE", "Bill of Lading", page, "BILL OF LADING")
    out.p2("CARRIER", carrier.name, page, "CARRIER NAME:")
    out.p2("SCAC", carrier.extra.get("scac"), page, "SCAC:")
    out.p2("PRO_NUMBER", doc.d("pro"), page, "Pro number:")
    out.p2("PACKAGE_COUNT", str(tot_pk), page, "# PKGS")
    out.p2("TOTAL_WEIGHT", str(tot_wt), page, "WEIGHT")
    out.p2("FREIGHT_TERMS", "Prepaid", page, "Freight Charge Terms:")
    out.p2("NMFC_NUMBER", "186620", page, "NMFC #")
    out.p2("FREIGHT_CLASS", "70", page, "CLASS")
    out.mark(page, "scribble", (40, cy + 74, 220, cy + 106), note="shipper signature")
    out.mark(page, "scribble", (400, cy + 74, 560, cy + 106), note="driver signature")
    out.mark(page, "hand", (160, 300, 300, 360), f"{doc.d('pallets', 1)} Pallets", angle=-6, note="receiving note")


def bol_branded(out: Out):
    """Manufacturer-branded BOL with barcodes, freeze warning and a supplement page."""
    doc = out.doc
    v = doc.vendor
    dc = v.extra.get("dc", (v.printed, *v.address))
    out.title = "Bill of Lading"
    carrier = doc.d("carrier_party", CARRIERS["keystone"])
    n = 2 if doc.d("supplement", True) else 1
    pen, page = out.new_page(LETTER)
    pen.rect(24, 40, 588, 770, 1)
    pen.text(30, 60, f"Date {fmt_date(doc.date, 'mmddyyyy')}", 9)
    pen.text(120, 60, "Bill of Lading", 11, "hebo")
    pen.text(300, 64, v.printed.split()[0], 18, "hebo")
    pen.line(24, 74, 588, 74, 1)
    pen.text(30, 88, "Ship From", 10, "hebo")
    pen.lines(30, 100, [*[d.upper() for d in dc], "USA"], 8.5)
    pen.text(340, 88, "Bill of Lading#", 9, "hebo")
    pen.text(430, 88, doc.d("bol"), 9, "hebo")
    pen.text(560, 88, f"Page 1 of {n}", 8, align="r")
    pen.barcode(360, 96, doc.d("bol"), height=24, unit=0.6)
    pen.text(30, 160, "Ship To", 10, "hebo")
    pen.lines(30, 172, [BUYER.extra["short"], *BUYER.address, "USA"], 8.5)
    for k, (a, b) in enumerate([("Carrier Name:", carrier.name), ("Trailer/Container", doc.d("trailer", "T71085")),
                                ("Seal#", doc.d("seal", "8839986")), ("Delivery#", doc.d("delivery")),
                                ("SCAC:", carrier.extra.get("scac")), ("Pro Number:", doc.d("pro"))]):
        pen.text(340, 140 + k * 12, a, 8.5, "hebo")
        pen.text(440, 140 + k * 12, b, 8.5)
    pen.barcode(370, 216, doc.d("pro"), height=20, unit=0.55)
    pen.text(30, 236, "THIRD PARTY FREIGHT CHARGES BILL TO:", 9, "hebo")
    pen.lines(30, 248, ["FOR OUTBOUND SHIPMENTS ONLY: Send to OTM via EDI or Portal.",
                        f"FOR PAYMENT INQUIRIES ONLY: Email ap@{v.key}.example"], 8)
    pen.text(30, 290, "Customer Order Number:", 9, "hebo")
    pen.text(160, 290, ", ".join(doc.po or []), 9)
    pen.text(340, 290, "Prepaid  X        Collect          3rd Party", 8.5, "hebo")
    pen.text(30, 306, "Special Instructions:", 8.5, "hebo")
    pen.lines(30, 318, ["PROTECT FROM FREEZE VALID OCTOBER 1 TO MAY 15 PENDING WEATHER",
                        "DOCK APPT REQD: DOCK CONTACT 555-0142", "Do not double stack."], 7.5)
    pen.text(180, 352, "PROTECT FROM FREEZE", 16, "hebo", color=DARK)
    pen.band(24, 362, 588, 374, "CARRIER INFORMATION", 8)
    rows = []
    for l in doc.lines:
        rows.append([q(l.shipped), q(l.weight), "", "X" if "MASTIC" in l.description else "", l.description[:40],
                     "42140", "55.0"])
    end = pen.table(24, 374, [(50, "c"), (70, "r"), (30, "c"), (30, "c"), (270, "l"), (60, "c"), (54, "c")],
                    ["Package\nQty", "Gross Weight", "H.M.\n(X)", "PFF\n(X)", "Commodity Description", "NMFC#", "Class"],
                    rows, size=8, lead=22, header_h=22)
    pen.text(30, end + 14, f"Total   {sum(int(l.weight) for l in doc.lines):,} LBS     Total # of Pallets  {doc.d('pallets', 14)}", 8.5, "hebo")
    pen.text(30, 700, "SHIPPER STATEMENT", 8, "hebo")
    pen.text(400, 700, "CARRIER SIGNATURE/PICKUP DATE", 8, "hebo")
    out.h("PO_NUMBER", doc.po, page, "Customer Order Number:")
    out.h("BOL_NUMBER", doc.d("bol"), page, "Bill of Lading#")
    out.h("DOC_DATE", doc.date.isoformat(), page, "Date")
    out.h("VENDOR_NAME", v.name, page, "logo / Ship From")
    out.h("DOC_TYPE", "Bill of Lading", page, "Bill of Lading")
    out.p2("CARRIER", carrier.name, page, "Carrier Name:")
    out.p2("SCAC", carrier.extra.get("scac"), page, "SCAC:")
    out.p2("PRO_NUMBER", doc.d("pro"), page, "Pro Number:")
    out.p2("TRAILER_NUMBER", doc.d("trailer", "T71085"), page, "Trailer/Container")
    out.p2("SEAL_NUMBERS", doc.d("seal", "8839986"), page, "Seal#")
    out.p2("DELIVERY_NUMBER", doc.d("delivery"), page, "Delivery#")
    out.p2("PALLET_COUNT", str(doc.d("pallets", 14)), page, "Total # of Pallets")
    out.p2("HAZMAT_FLAG", "true", page, "H.M. (X)")
    out.mark(page, "hand", (30, end + 22, 200, end + 90), "PACKING LIST\nMATCH DELIVERY\n14 PLTS", note="receiving note")
    out.mark(page, "scribble", (420, end + 30, 570, end + 80), note="signature")
    out.mark(page, "hand", (100, 704, 260, 740), "Tyler Quinn", note="shipper signature")
    if n == 2:
        pen, page2 = out.new_page(LETTER)
        pen.text(30, 60, f"Date {fmt_date(doc.date, 'mmddyyyy')}", 9)
        pen.text(120, 60, "Bill of Lading - Supplement", 11, "hebo")
        pen.text(560, 60, f"Page 2 of {n}", 8, align="r")
        pen.text(30, 84, f"Bill of Lading#  {doc.d('bol')}", 9, "hebo")
        pen.table(30, 100, [(110, "l"), (110, "l"), (200, "l"), (80, "r")],
                  ["Customer Order", "Delivery", "Material", "Qty"],
                  [[", ".join(doc.po or []), doc.d("delivery"), f"{l.vendor_item} {l.description[:24]}", q(l.shipped)]
                   for l in doc.lines], size=8, lead=13)
    out.p2("PAGE_COUNT", str(n), 1, "Page 1 of")


# ---------------------------------------------------------------------------
# Carrier delivery receipt (not an onboarded type)
# ---------------------------------------------------------------------------

def delivery_receipt(out: Out):
    doc = out.doc
    carrier = doc.d("carrier_party", CARRIERS["ridgeline"])
    out.title = "DELIVERY RECEIPT"
    pages = doc.d("pages", 1)
    po_text = doc.d("po_text", ", ".join(doc.po or []))
    for index in range(1, pages + 1):
        pen, page = out.new_page(LETTER)
        pen.text(40, 50, carrier.printed.split()[0], 22, "hebo")
        pen.lines(150, 34, [*carrier.address, f"({carrier.phone})", f"www.{carrier.key}.example"], 6.5)
        pen.rect(250, 28, 310, 56, 0.8)
        pen.lines(254, 38, ["DELIVERY", "RECEIPT"], 8, "hebo")
        pen.barcode(380, 28, doc.d("pro"), height=28, unit=0.6)
        pen.table(30, 64, [(50, "l"), (50, "l"), (60, "l"), (60, "l")], ["Date", "Origin", "Destination", "P.O. #"],
                  [[fmt_date(doc.date, "mdyy"), "RLD 122", "JCT 176", po_text]], size=7.5, lead=11, header_fill=None)
        pen.text(32, 102, "Shipper BL or GBL Number", 6.5)
        pen.text(32, 112, doc.d("shipper_bl", ""), 8)
        if index == 1:
            pen.text(32, 150, "Consignee   B001263", 8)
            pen.lines(46, 162, [BUYER.extra["short"], *BUYER.address], 9)
            pen.text(32, 210, f"Shipper   B102506          Appointment: {fmt_date(doc.date, 'mdyy')} 8:00-12:30", 8)
            pen.lines(46, 222, [doc.vendor.printed.upper(), *[a.upper() for a in doc.vendor.address]], 9)
            out.h("PO_NUMBER", doc.po, page, "P.O. #")
            out.h("DOC_DATE", doc.date.isoformat(), page, "Date")
            out.h("VENDOR_NAME", None, page, None)
            out.h("DOC_TYPE", None, page, None)
            out.p2("PRO_NUMBER", doc.d("pro"), page, "barcode")
            out.p2("CARRIER", carrier.name, page, "letterhead")
        pen.text(32, 270, "# PCS.   HM   Description", 7, "hebo")
        pen.text(470, 270, "Weight/Lbs", 7, "hebo")
        pen.rect(520, 262, 580, 600, 0, fill=GREY)
        pen.text(530, 284, "PREPAID", 8, "hebo")
        items = doc.d("items") or [("PT", "SAID TO CONTAIN", ""), ("CS", "00692 CS ON SHIPPER WRAPPED SKIDS", ""),
                                   ("CS", "MATERIAL NOT REGULATED FOR TRANSPORT, ADHESIVES, NOI", "118"),
                                   ("CS", "CAULKING OR GLAZIER'S COMPOUNDS, NOI", "6,457"),
                                   ("PT", "TARE WEIGHT", "154"), ("", "CALL FOR DELIVERY APPOINTMENT***", ""),
                                   ("", f"DEL# {doc.d('delivery', '969761756')}", "")]
        y = 290
        pen.text(40, y, str(doc.d("pieces", 7)), 9)
        for code, text, wt in items:
            pen.text(80, y, code, 9)
            pen.text(110, y, text, 9)
            pen.text(500, y, wt, 9, align="r")
            y += 14
        if index < pages:
            pen.text(110, y + 10, "---CONTINUED NEXT PAGE---", 9)
        pen.rect(30, 620, 580, 700, 0.6)
        pen.lines(34, 630, ["Rec'd the above in good condition except as noted above", "Firm"], 7)
        pen.text(160, 640, "Received By", 9, "hebo")
        if index == 1:
            out.mark(page, "hand", (320, 380, 470, 450), f"DLVD\n{fmt_date(doc.d('received', doc.date), 'mdyy')}\n{doc.d('pieces', 7)} Pallets",
                     angle=-8, note="received note")
    out.p2("PAGE_COUNT", str(pages), 1, "CONTINUED NEXT PAGE marker")


# ---------------------------------------------------------------------------
# Unknown / out-of-scope documents and separators
# ---------------------------------------------------------------------------

def vendor_statement(out: Out):
    doc = out.doc
    v = doc.vendor
    out.title = "STATEMENT OF ACCOUNT"
    pen, page = out.new_page(LETTER)
    pen.text(40, 60, v.printed, 14, "hebo")
    pen.lines(40, 74, list(v.address), 8)
    pen.text(570, 60, "STATEMENT OF ACCOUNT", 13, "hebo", align="r")
    pen.text(570, 76, f"Statement date: {fmt_date(doc.date, 'mmddyyyy')}", 8.5, align="r")
    pen.text(40, 120, "Customer:", 8.5, "hebo")
    pen.lines(100, 120, [BUYER.printed, *BUYER.address], 8.5)
    rows = []
    bal = Decimal(0)
    for k, (inv, po, amt) in enumerate(doc.d("entries")):
        bal += Decimal(amt)
        rows.append([fmt_date(doc.date, "mmddyy"), inv, po, fmt_amount(Decimal(amt)), fmt_amount(bal)])
    end = pen.table(40, 180, [(70, "l"), (100, "l"), (120, "l"), (100, "r"), (100, "r")],
                    ["Date", "Invoice", "Customer PO", "Amount", "Balance"], rows, size=8.5, lead=15)
    pen.text(500, end + 20, f"Balance due: {fmt_amount(bal)}", 10, "hebo", align="r")
    out.h("PO_NUMBER", None, page, None)
    out.h("DOC_TYPE", None, page, None)
    out.h("VENDOR_NAME", v.name, page, "letterhead")
    out.h("DOC_DATE", doc.date.isoformat(), page, "Statement date:")


def cert_analysis(out: Out):
    doc = out.doc
    v = doc.vendor
    out.title = "CERTIFICATE OF ANALYSIS"
    pen, page = out.new_page(LETTER)
    pen.text(306, 60, v.printed, 13, "hebo", align="c")
    pen.text(306, 90, "CERTIFICATE OF ANALYSIS", 16, "hebo", align="c")
    info = [("Product:", doc.lines[0].description), ("Lot No.:", doc.lines[0].lot), ("Customer PO:", ", ".join(doc.po or [])),
            ("Manufacture date:", fmt_date(doc.date, "mmddyyyy")), ("Expiry:", "12 months from manufacture")]
    for k, (a, b) in enumerate(info):
        pen.text(80, 140 + k * 14, a, 9, "hebo")
        pen.text(200, 140 + k * 14, b, 9)
    pen.table(80, 230, [(180, "l"), (120, "l"), (120, "l")], ["Test", "Specification", "Result"],
              [["Viscosity (cP)", "45,000 - 60,000", "52,300"], ["Specific gravity", "1.45 - 1.55", "1.49"],
               ["Open time (min)", ">= 20", "26"], ["Appearance", "White paste", "Conforms"]], size=9, lead=16)
    pen.text(80, 400, "Approved by Quality Assurance", 9)
    out.h("PO_NUMBER", doc.po, page, "Customer PO:")
    out.h("DOC_TYPE", None, page, None)
    out.h("VENDOR_NAME", v.name, page, "letterhead")
    out.h("DOC_DATE", doc.date.isoformat(), page, "Manufacture date:")


def fax_cover(out: Out):
    doc = out.doc
    v = doc.vendor
    out.title = "FAX"
    pen, page = out.new_page(LETTER)
    pen.text(306, 80, "FAX", 40, "hebo", align="c")
    info = [("To:", BUYER.printed + " - Purchasing"), ("From:", v.printed), ("Date:", fmt_date(doc.date, "long")),
            ("Pages:", "1 (including cover)"), ("Re:", doc.d("re"))]
    for k, (a, b) in enumerate(info):
        pen.text(80, 160 + k * 20, a, 11, "hebo")
        pen.text(160, 160 + k * 20, b, 11)
    pen.lines(80, 300, doc.d("body", ["Please see the attached revised ship schedule.",
                                      "Backordered items will ship complete next week."]), 10.5)
    out.h("PO_NUMBER", None, page, None)
    out.h("DOC_TYPE", None, page, None)
    out.h("VENDOR_NAME", v.name, page, "From:")
    out.h("DOC_DATE", doc.date.isoformat(), page, "Date:")


def separator_sheet(out: Out):
    out.title = "DOCUMENT SEPARATOR"
    pen, page = out.new_page(LETTER)
    pen.text(306, 300, "DOCUMENT SEPARATOR", 26, "hebo", align="c")
    pen.text(306, 330, "PATCH T - do not index this page", 11, align="c")
    pen.barcode(220, 360, "PATCHT", height=60, unit=1.6)
    for x in (60, 552):
        pen.rect(x - 20, 80, x + 20, 712, 0, fill=BLACK)
