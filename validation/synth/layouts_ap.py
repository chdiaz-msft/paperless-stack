"""AP / freight & service invoice collection layouts."""

from __future__ import annotations

from decimal import Decimal

from .model import BUYER, fmt_amount, fmt_date, money
from .pen import DARK, GREY, LETTER, Out, Pen


def _ap_headers(out, page, doc, *, doc_type, id_anchor, date_anchor, amount, amount_anchor, vendor_anchor):
    out.h("VENDOR_NAME", doc.vendor.name, page, vendor_anchor)
    out.h("DOC_TYPE", doc_type, page, out.title)
    out.h("DOC_NATURE", doc.nature, page, "inferred from vendor and charges")
    out.h("DOC_ID", doc.d("doc_id"), page, id_anchor)
    out.h("DOC_DATE", doc.date.isoformat(), page, date_anchor)
    out.h("AMOUNT_DUE", str(amount), page, amount_anchor)
    out.p2("VENDOR_NAME_PRINTED", doc.vendor.printed, page, vendor_anchor)


def freight_bill_block(out: Out, pen: Pen, page: int, top: float):
    """Draw one carrier freight bill in a 380pt-tall band starting at ``top``."""
    doc = out.doc
    c = doc.vendor
    out.title = "FREIGHT BILL"
    y = top
    pen.text(580, y + 8, f"{doc.d('acct', '8087')} Page {doc.d('seq', 1)}", 8, "cour", align="r")
    pen.rect(30, y + 14, 582, y + 300, 0.8)
    pen.text(40, y + 40, "FREIGHT BILL", 14, "hebo")
    pen.text(450, y + 36, c.printed, 13, "hebo", align="c")
    pen.text(450, y + 48, "Serving the coast and the islands", 7, "heit", align="c")
    pen.text(450, y + 64, f"{c.printed.title()}  {c.address[0]}  {c.address[1]}   Phone: {c.phone}", 5.8, align="c")
    pen.rect(36, y + 48, 160, y + 72, 0.5)
    pen.text(98, y + 56, "Freight Bill Number", 6.5, align="c")
    pen.text(98, y + 68, doc.d("doc_id"), 9, "cour", align="c")
    pen.table(30, y + 74, [(70, "c"), (40, "c"), (40, "c"), (60, "c"), (50, "c"), (60, "c"), (50, "c"), (90, "c"), (92, "c")],
              ["PRO DATE", "FM C/L", "TO C/L", "CPCD REV", "CPCD %", "C/L REV", "C/L %", "C/L PRO NUMBER", "C/L DATE"],
              [[fmt_date(doc.date, "mmddyy"), "OHEX", "OHEX", fmt_amount(doc.d("total")), "100", "", "", "", ""]],
              size=6.5, lead=11, font="cour")
    pen.text(34, y + 110, f"Consignee  Acct#  9999   Ref# {doc.d('ref')}", 7)
    pen.text(300, y + 110, f"Bill To   Shipper   Acct# {doc.d('acct', '8087')}", 7)
    pen.lines(40, y + 124, list(doc.d("consignee")), 8, "cour")
    pen.lines(330, y + 124, [BUYER.extra["long"][:34], BUYER.extra["long"][34:], *BUYER.address], 8, "cour")
    pen.band(30, y + 168, 582, y + 178, "", fill=GREY)
    for x, label in [(34, "Pieces"), (200, "Description"), (400, "Weight"), (460, "Rate"), (510, "Charges"), (556, "Terms")]:
        pen.text(x, y + 176, label, 6.5, "hebo")
    yy = y + 192
    base = Decimal(doc.d("base"))
    fuel_pct = Decimal(doc.d("fuel_pct"))
    fuel = money(base * fuel_pct / 100)
    for pieces, desc in doc.d("items"):
        pen.text(40, yy, str(pieces) if pieces else "", 8, "cour")
        pen.text(80, yy, desc, 8, "cour")
        yy += 11
    pen.text(420, y + 192, str(doc.d("weight")), 8, "cour", align="r")
    pen.text(490, y + 192, fmt_amount(doc.d("rate")), 8, "cour", align="r")
    pen.text(545, y + 192, fmt_amount(base), 8, "cour", align="r")
    pen.text(575, y + 192, "PPD", 8, "cour", align="r")
    pen.text(100, yy, f"{fuel_pct:.2f} % FUEL SURCHARGE", 8, "cour")
    pen.text(545, yy, fmt_amount(fuel), 8, "cour", align="r")
    yy += 18
    pen.text(40, yy, "-----", 8, "cour")
    pen.text(40, yy + 11, str(sum(p for p, _ in doc.d("items"))), 8, "cour")
    pen.text(100, yy + 11, "TOTAL", 8, "cour")
    pen.text(420, yy + 11, str(doc.d("weight")), 8, "cour", align="r")
    pen.text(545, yy + 11, fmt_amount(base + fuel), 8, "cour", align="r")
    total = base + fuel
    assert total == Decimal(doc.d("total")), (doc.id, total, doc.d("total"))
    _ap_headers(out, page, doc, doc_type="Freight Bill", id_anchor="Freight Bill Number", date_anchor="PRO DATE",
                amount=total, amount_anchor="TOTAL", vendor_anchor="letterhead")
    out.p2("PRO_NUMBER", doc.d("doc_id"), page, "Freight Bill Number")
    out.p2("WEIGHT", str(doc.d("weight")), page, "Weight")
    out.p2("FUEL_SURCHARGE_PCT", str(fuel_pct), page, "FUEL SURCHARGE")
    out.p2("COUNTERPARTY", doc.d("consignee")[0], page, "Consignee")
    out.p2("HAZMAT_FLAG", "true" if any("UN" in d for _, d in doc.d("items")) else "false", page, "Description")
    out.mark(page, "hand", (520, y + 116, 575, y + 150), "AP", note="AP initials")


def freight_bill(out: Out):
    pen, page = out.new_page(LETTER)
    freight_bill_block(out, pen, page, 20)


def freight_invoice(out: Out):
    """LTL carrier freight invoice; PO may be 'IN BODY' with the real value in line detail."""
    doc = out.doc
    c = doc.vendor
    out.title = "Freight Invoice"
    pen, page = out.new_page(LETTER)
    pen.text(40, 50, c.printed, 15, "hebo")
    pen.text(40, 60, "WE DELIVER THE NORTHEAST", 6, "hebo")
    pen.text(40, 70, f"{c.address[0]}  {c.address[1]}", 6)
    pen.text(560, 40, "Freight Invoice", 10, "hebo", align="r")
    po_header = doc.d("po_header")
    info = [("FREIGHT BILL #", doc.d("doc_id")), ("PICK UP DATE", fmt_date(doc.d("pickup", doc.date), "long")),
            ("BILL OF LADING #", doc.d("bol", "IN BODY")), ("PURCHASE ORDER #", po_header),
            ("FREIGHT TERMS", "PREPAID"), ("INVOICE DATE", fmt_date(doc.date, "long")),
            ("PLEASE PAY THIS AMOUNT", f"${fmt_amount(doc.d('total'))}")]
    for k, (a, b) in enumerate(info):
        pen.text(380, 56 + k * 9, a, 6.5, "hebo")
        pen.text(580, 56 + k * 9, b, 6.5, align="r")
    pen.lines(60, 130, [BUYER.extra["short"] + " CO", *BUYER.address], 7.5)
    pen.text(150, 196, "View and print images of your documents on our website", 6.5, "hebo")
    pen.rect(30, 200, 582, 250, 0.6)
    for x, label, lines in [(34, "Consignee", doc.d("consignee")), (230, "Shipper", (BUYER.extra["short"] + " CO", *BUYER.address)),
                            (410, "Bill To", (BUYER.extra["short"] + " CO", *BUYER.address))]:
        pen.text(x, 209, label, 6.5, "hebo")
        pen.lines(x, 218, list(lines), 6.2, lead=7)
    pen.text(34, 270, "Pieces  Cont.   Description", 6.5, "hebo")
    pen.text(400, 270, "Class    Weight    Rate     Amount", 6.5, "hebo")
    y = 282
    for text in doc.d("detail"):
        pen.text(40, y, text, 6.5)
        y += 8
    for desc, amt in doc.d("charges"):
        pen.text(60, y, desc, 6.5)
        pen.text(575, y, fmt_amount(Decimal(amt)), 6.5, align="r")
        y += 8
    pen.text(440, y + 10, f"Total Weight = {doc.d('weight')}   Amount = ${fmt_amount(doc.d('total'))}", 6.5, "hebo")
    pen.text(40, 560, "**PLEASE NOTE OUR NEW REMITTANCE ADDRESS** PO BOX 536255 HILLTOWN, PA 15999-6255", 7, "hebo")
    pen.text(320, 600, "PLEASE PAY", 11)
    pen.text(320, 612, "THIS AMOUNT", 11)
    pen.text(440, 606, f"${fmt_amount(doc.d('total'))}", 12)
    pen.text(80, 640, "ORIGINAL INVOICE", 11)
    pen.text(80, 650, "TERMS N15 DAYS", 6)
    total = Decimal(doc.d("total"))
    assert total == sum(Decimal(a) for _, a in doc.d("charges")), doc.id
    _ap_headers(out, page, doc, doc_type="Freight Invoice", id_anchor="FREIGHT BILL #", date_anchor="INVOICE DATE",
                amount=total, amount_anchor="PLEASE PAY THIS AMOUNT", vendor_anchor="letterhead")
    po_value = doc.po
    out.h("PO_NUMBER", po_value, page, doc.d("po_anchor", "PURCHASE ORDER #"))
    out.p2("BOL_NUMBER", doc.d("bol") if doc.d("bol") not in (None, "IN BODY") else None, page, "BILL OF LADING #")
    out.p2("WEIGHT", str(doc.d("weight")), page, "Total Weight")
    out.p2("TERMS", "N15 DAYS", page, "TERMS")
    out.p2("ACCESSORIAL_CHARGES", ", ".join(d for d, _ in doc.d("charges")[1:]), page, "charges")
    out.mark(page, "hand", (500, 120, 560, 150), "AP", note="AP initials")


def equipment_invoice(out: Out):
    doc = out.doc
    c = doc.vendor
    out.title = "INVOICE"
    pen, page = out.new_page(LETTER)
    pen.text(40, 50, c.printed.split()[0].upper(), 18, "hebo")
    pen.lines(40, 64, [*c.address, f"Tel: {c.phone}"], 6.5)
    pen.text(570, 46, "INVOICE", 12, "hebo", align="r")
    meta = [("Invoice:", doc.d("doc_id")), ("Invoice Date:", fmt_date(doc.date, "mdy")), ("Terms:", "Net 10"),
            ("Due Date:", fmt_date(doc.d("due", doc.date), "mdy"))]
    for k, (a, b) in enumerate(meta):
        pen.text(500, 60 + k * 9, a, 7, "hebo", align="r")
        pen.text(570, 60 + k * 9, b, 7, align="r")
    pen.text(40, 120, "Sold to:", 7)
    pen.lines(60, 130, [BUYER.extra["short"].title(), "Accounts Payable", *BUYER.address], 7)
    pen.text(330, 120, "Shipped to:", 7)
    pen.lines(350, 130, [BUYER.extra["short"].title(), *BUYER.address], 7)
    pen.text(330, 176, f"Ship to Customer #: {doc.d('customer', '177996')}", 6.5)
    pen.band(30, 200, 582, 212, "", fill=DARK)
    for x, label in [(40, "Purchase Order"), (140, "Requested By"), (240, "Cycle Billing"), (360, "Payment Terms")]:
        pen.text(x, 209, label, 6.5, "hebo", color=(1, 1, 1))
    pen.text(40, 222, doc.d("cust_po", "see agreement"), 6.5)
    pen.text(240, 222, "Cycle Billing", 6.5)
    pen.text(360, 222, "Prepay Auto", 6.5)
    pen.band(30, 232, 582, 244, "", fill=DARK)
    for x, label in [(40, "Description"), (430, "Unit Price"), (520, "Extended Price")]:
        pen.text(x, 241, label, 6.5, "hebo", color=(1, 1, 1))
    y = 260
    pen.text(40, y, f"{doc.d('billing_label', 'Maintenance Billing')} for the Month of {fmt_date(doc.d('period', doc.date), 'long').split()[0]} 2026", 7)
    y += 12
    sub = Decimal(0)
    for serial, desc, amt in doc.d("units"):
        pen.text(40, y, f"Serial: {serial}   {desc}", 7)
        pen.text(570, y, fmt_amount(Decimal(amt)), 7, align="r")
        sub += Decimal(amt)
        y += 10
    pen.text(40, y + 6, f"Billing Agreement: {doc.d('agreement')}", 7, "hebo")
    tax = Decimal(doc.d("tax", "0"))
    total = sub + tax
    for k, (a, b) in enumerate([("Sub Total:", sub), ("Sales Tax:", tax), ("Total:", total), ("Amount Paid:", Decimal(0)),
                                ("Total Due:", total)]):
        pen.text(500, 600 + k * 10, a, 7, "hebo", align="r")
        pen.text(570, 600 + k * 10, f"${fmt_amount(b)}", 7, align="r")
    pen.lines(40, 610, ["Please Remit to:", c.printed, *c.address], 7)
    pen.text(500, 670, f"Invoice: {doc.d('doc_id')}", 6.5, align="r")
    pen.text(500, 678, f"Billing Agreement: {doc.d('agreement')}", 6.5, align="r")
    pen.text(306, 760, "Page 1 of 1", 6, align="c")
    _ap_headers(out, page, doc, doc_type="Invoice", id_anchor="Invoice:", date_anchor="Invoice Date:",
                amount=total, amount_anchor="Total Due:", vendor_anchor="letterhead / Please Remit to")
    out.h("AGREEMENT_NO", doc.d("agreement"), page, "Billing Agreement:")
    out.p2("SERIAL_NUMBERS", ", ".join(s for s, _, _ in doc.d("units")), page, "Serial:")
    out.p2("DUE_DATE", doc.d("due", doc.date).isoformat(), page, "Due Date:")
    out.p2("CUSTOMER_NO", doc.d("customer", "177996"), page, "Ship to Customer #:")
    out.mark(page, "hand", (460, 120, 540, 150), "ok", note="approval initials")


def vehicle_lease_invoice(out: Out):
    """Lease invoice: summary page plus continuation pages that carry no vendor name."""
    doc = out.doc
    c = doc.vendor
    out.title = "Invoice"
    memos = doc.d("memos")
    per = 5
    groups = [memos[i:i + per] for i in range(0, len(memos), per)]
    total = money(sum(Decimal(m[2]) for m in memos))
    pen, page = out.new_page(LETTER)
    pen.text(40, 50, c.printed.split()[0].title(), 20, "hebo")
    pen.text(40, 62, "Ever moving.", 7, "heit")
    pen.text(40, 86, "Invoice", 14, "hebo")
    pen.text(40, 98, fmt_date(doc.date, "long"), 8)
    pen.text(560, 86, "Page  1", 7, align="r")
    pen.lines(200, 120, [doc.d("district_line", "3075-079915"), BUYER.extra["long"], "ACCOUNTS PAYABLE", *BUYER.address], 7.5, "cour")
    for k, (a, b) in enumerate([("Invoice number", doc.d("doc_id")), ("Customer number", doc.d("customer", "00261-079915")),
                                ("District number", "3075"), ("District name", "LONG ISLAND")]):
        pen.text(420, 130 + k * 9, a, 7)
        pen.text(510, 130 + k * 9, b, 7)
    pen.text(40, 220, f"Payment due  {fmt_date(doc.d('due', doc.date), 'mmddyy')}", 11, "hebo")
    pen.lines(80, 240, ["Remit to:", c.printed, *c.address, f"Please indicate the invoice number {doc.d('doc_id')} on your remittance"], 7)
    pen.text(420, 240, "Total due", 9, "hebo")
    pen.text(560, 240, f"${fmt_amount(total)}", 9, "hebo", align="r")
    pen.text(40, 320, "Summary of charges", 11, "hebo")
    pen.table(40, 330, [(90, "l"), (70, "r"), (70, "r"), (70, "r"), (70, "r"), (70, "r"), (82, "r")],
              ["Vehicle", "Fixed", "Variable", "Fuel", "Other*", "Tax", "Total"],
              [["Miscellaneous", "", "", "", fmt_amount(total), "", fmt_amount(total)], ["Total charges", "", "", "", "", "", fmt_amount(total)]],
              size=7.5, lead=12, header_fill=None)
    pen.text(40, 400, "* Other may include accident charges, service and repairs, accessory charges, customer vehicle fuel.", 6)
    pen.text(40, 440, "News", 11, "hebo")
    pen.lines(40, 454, ["ALERT: We are aware of email phishing scams fraudulently using our name, email addresses",
                        "and look-alike domains. We will never ask you to change banking details by email."], 7)
    _ap_headers(out, page, doc, doc_type="Invoice", id_anchor="Invoice number", date_anchor="Invoice (date line)",
                amount=total, amount_anchor="Total due", vendor_anchor="logo / Remit to")
    out.p2("DUE_DATE", doc.d("due", doc.date).isoformat(), page, "Payment due")
    out.p2("CUSTOMER_NO", doc.d("customer", "00261-079915"), page, "Customer number")
    out.mark(page, "hand", (520, 30, 580, 60), "AP", note="AP initials")
    for index, group in enumerate(groups, 2):
        pen, local = out.new_page(LETTER)
        pen.text(40, 40, BUYER.extra["long"].title(), 7)
        pen.text(40, 48, fmt_date(doc.date, "long"), 7)
        pen.text(560, 40, f"Page  {index}", 7, align="r")
        pen.text(560, 48, f"Invoice  {doc.d('doc_id')}", 7, align="r")
        pen.text(560, 56, "District  3075", 7, align="r")
        pen.text(40, 86, "MISC.", 9, "hebo")
        pen.text(90, 86, "Miscellaneous charges", 12, "hebo")
        y = 110
        for memo, desc, amt in group:
            pen.text(40, y, "Miscellaneous charges", 8, "hebo")
            pen.lines(50, y + 10, [f"Memo number:  {memo}", f"Memo date:  {fmt_date(doc.date, 'mmddyy')}", "Description:",
                                   desc], 6.5, lead=8)
            pen.text(560, y + 44, fmt_amount(Decimal(amt)), 7, align="r")
            pen.text(40, y + 56, f"Total miscellaneous charge - memo number {memo}", 7, "hebo")
            pen.text(560, y + 56, fmt_amount(Decimal(amt)), 7, "hebo", align="r")
            y += 76
        if index == len(groups) + 1:
            pen.text(40, y + 10, "Total miscellaneous charges", 8, "hebo")
            pen.text(560, y + 10, fmt_amount(total), 8, "hebo", align="r")
    out.p2("PAGE_COUNT", str(1 + len(groups)), 1, "Page")


def customs_invoice(out: Out):
    doc = out.doc
    c = doc.vendor
    out.title = "INVOICE"
    pen, page = out.new_page(LETTER)
    pen.lines(40, 40, [c.printed.upper(), f"Phone - {c.phone}", *c.address, f"ops@{c.key}.example"], 7)
    pen.text(40, 110, "INVOICE", 16, "hebo")
    pen.lines(40, 126, ["T", "O"], 8, "hebo")
    pen.lines(56, 126, [BUYER.extra["long"], *BUYER.address], 7)
    pen.table(380, 104, [(90, "c"), (110, "c")], ["INVOICE NO.", "INVOICE DATE"],
              [[doc.d("doc_id"), fmt_date(doc.date, "mmddyy")]], size=7, lead=11)
    pen.text(470, 140, f"CLIENT REF. NO.  {doc.d('client_ref', '')}", 6.5, align="c")
    pen.text(380, 160, f"Importer: {BUYER.extra['long'][:36]}", 6.5)
    pen.text(380, 168, f"Consignee: {BUYER.extra['long'][:36]}", 6.5)
    pen.table(40, 180, [(330, "l"), (200, "l")], ["CARRIER", "COUNTRY"], [[doc.d("vessel"), doc.d("origin")]], size=7, lead=11)
    pen.text(306, 214, "BILLS OF LADING, AIRWAYBILL, HOUSE AIRWAYBILL NO.", 6.5, "hebo", align="c")
    pen.text(40, 224, f"Master: {doc.d('mbol')}   House: {doc.d('hbol')}", 7)
    pen.text(306, 236, "SHIPMENT", 6.5, "hebo", align="c")
    pen.table(40, 240, [(130, "l"), (90, "c"), (120, "c"), (90, "c"), (100, "c")],
              ["DESCRIPTION", "ARRIVAL", "ENTRY TYPE", "ENTRY NO.", "GROSS WEIGHT"],
              [["HARDWARE", fmt_date(doc.d("arrival", doc.date), "mmddyy"), "01", doc.d("entry"), doc.d("gross", "4,960 Kgs")]],
              size=7, lead=11)
    pen.text(40, 290, f"Container: {doc.d('container')}", 7)
    pen.text(40, 300, f"Commercial Invoice Nos: {doc.d('ci')}", 6.5)
    pen.text(40, 318, "DESCRIPTION", 7, "hebo")
    pen.text(570, 318, "AMOUNT (USD)", 7, "hebo", align="r")
    y = 332
    total = Decimal(0)
    for desc, amt in doc.d("charges"):
        pen.text(60, y, desc, 7)
        pen.text(570, y, fmt_amount(Decimal(amt)), 7, align="r")
        total += Decimal(amt)
        y += 10
    duties = Decimal(doc.d("duties"))
    pen.text(40, 690, f"Duties and Fees of ${fmt_amount(duties)} will be paid from your ACH account on or before "
                      f"{fmt_date(doc.d('ach_date', doc.date), 'mmddyy')}", 7, "hebo")
    pen.text(380, 720, "NET 30 DAYS", 8, "hebo")
    pen.text(470, 720, "Balance (USD):", 8, "hebo")
    pen.text(570, 720, fmt_amount(total), 9, "hebo", align="r")
    _ap_headers(out, page, doc, doc_type="Invoice", id_anchor="INVOICE NO.", date_anchor="INVOICE DATE",
                amount=total, amount_anchor="Balance (USD):", vendor_anchor="letterhead")
    out.h("ENTRY_NO", doc.d("entry"), page, "ENTRY NO.")
    out.h("DUTIES_ACH_AMOUNT", str(duties), page, "Duties and Fees of")
    out.p2("MASTER_BOL", doc.d("mbol"), page, "Master:")
    out.p2("HOUSE_BOL", doc.d("hbol"), page, "House:")
    out.p2("CONTAINER_NO", doc.d("container"), page, "Container:")
    out.p2("COUNTRY_OF_ORIGIN", doc.d("origin"), page, "COUNTRY")
    out.p2("CARRIER_VESSEL", doc.d("vessel"), page, "CARRIER")
    out.p2("ARRIVAL_DATE", doc.d("arrival", doc.date).isoformat(), page, "ARRIVAL")
    out.mark(page, "hand", (520, 30, 580, 60), "AP", note="AP initials")


def software_invoice(out: Out):
    doc = out.doc
    c = doc.vendor
    out.title = "Invoice"
    pen, page = out.new_page(LETTER)
    pen.rect(0, 0, 612, 70, 0, fill=(0.13, 0.2, 0.33))
    pen.text(40, 44, c.printed, 18, "hebo", color=(1, 1, 1))
    pen.text(40, 110, "Invoice", 22, "hebo")
    meta = [("Invoice #", doc.d("doc_id")), ("Invoice date", fmt_date(doc.date, "long")),
            ("Due date", fmt_date(doc.d("due", doc.date), "long")), ("Agreement No.", doc.d("agreement")),
            ("Customer No.", doc.d("customer", "CUST-004471")), ("Service period", doc.d("period"))]
    for k, (a, b) in enumerate(meta):
        pen.text(340, 100 + k * 14, a, 9, "hebo")
        pen.text(440, 100 + k * 14, b, 9)
    pen.text(40, 140, "Bill to", 9, "hebo")
    pen.lines(40, 152, [BUYER.printed.title(), "Attn: Accounts Payable", *BUYER.address], 9)
    rows = []
    total = Decimal(0)
    for desc, qty, price in doc.d("items"):
        amt = money(Decimal(qty) * Decimal(price))
        total += amt
        rows.append([desc, str(qty), f"${fmt_amount(Decimal(price))}", f"${fmt_amount(amt)}"])
    end = pen.table(40, 250, [(300, "l"), (50, "r"), (90, "r"), (92, "r")], ["Description", "Qty", "Unit price", "Amount"],
                    rows, size=9, lead=18, header_fill=(0.92, 0.93, 0.96), grid=False)
    pen.line(330, end + 10, 572, end + 10, 0.8)
    pen.text(470, end + 28, "Amount due (USD)", 10, "hebo", align="r")
    pen.text(572, end + 28, f"${fmt_amount(total)}", 12, "hebo", align="r")
    pen.text(40, 740, f"Questions? billing@{c.key}.example · Pay online at pay.{c.key}.example/{doc.d('doc_id')}", 8, color=DARK)
    _ap_headers(out, page, doc, doc_type="Invoice", id_anchor="Invoice #", date_anchor="Invoice date",
                amount=total, amount_anchor="Amount due (USD)", vendor_anchor="letterhead")
    out.h("AGREEMENT_NO", doc.d("agreement"), page, "Agreement No.")
    out.p2("SERVICE_PERIOD", doc.d("period"), page, "Service period")
    out.p2("CUSTOMER_NO", doc.d("customer", "CUST-004471"), page, "Customer No.")
    out.p2("DUE_DATE", doc.d("due", doc.date).isoformat(), page, "Due date")
