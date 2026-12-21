"""The validation corpus: every source file, its documents and its variations."""

from __future__ import annotations

import copy
from datetime import date, timedelta
from decimal import Decimal

from .assemble import Blank, Part, Repeat, Separator, Shared, Source
from .model import AP_VENDORS, CARRIERS, VENDORS, make_lines, money
from .pen import A4, HALF_LETTER, LEGAL, LETTER, TABLOID, Doc
from .scan import Scan

D = date

# Scan presets -------------------------------------------------------------
OFFICE = Scan(dpi=200, mode="bw", skew=0.35, noise=0.0007)
CLEAN = Scan(dpi=200, mode="bw", skew=0.0, noise=0.0002, edge=False)
SIDEWAYS = OFFICE.with_(rotate=270, skew=-0.3)          # landscape form scanned on a portrait sheet
SIDEWAYS_R = OFFICE.with_(rotate=90, skew=0.25)
GRAY = Scan(dpi=150, mode="gray", skew=-0.5, noise=0.0004, jpeg=55)
DOTMATRIX = OFFICE.with_(rotate=90, blur=0.5, fade=0.15)
LIGHT = OFFICE.with_(fade=0.35, noise=0.0012)
CHEAP = Scan(dpi=150, mode="bw", skew=0.9, noise=0.0015)
HAND_ONLY = OFFICE                                         # alias for readability


def vendor(key):
    return VENDORS[key]


def pick(lines, start, stop=None):
    """Pick-list run: renumbered copy of a line slice."""
    chosen = copy.deepcopy(lines[start:stop])
    for n, line in enumerate(chosen, 1):
        line.number = n
    return chosen


def shipped_only(lines):
    return [l for l in lines if l.shipped]


# ---------------------------------------------------------------------------
# A. Vendor packets: one file per document, as receiving scans them
# ---------------------------------------------------------------------------

def packet_brightline():
    v = vendor("brightline")
    po, po2 = "261104-00", "261099-00"
    lines = make_lines("brightline", 26, "261104", backorders=2)
    tag = ["packet", "vendor:brightline"]
    docs = {
        "po": Doc("bl-po-261104", "po", "buyer_po", v, [po], D(2026, 2, 20), lines,
                  data={"terms": "2% 60 DAYS", "received": D(2026, 3, 13)}, tags=tag + ["landscape-content"]),
        "inv": Doc("bl-inv-si552187", "invoice", "inv_classic", v, [po], D(2026, 3, 12), lines,
                   data={"doc_id": "SI552187", "order_no": "SO448120", "order_date": D(2026, 2, 20),
                         "terms": "5/11/2026  2% 60, NET 60"}, tags=tag + ["backorder", "label-distractor"]),
        "pack": Doc("bl-pack-ps118720", "packing", "pack_summary", v, [po], D(2026, 3, 12), shipped_only(lines),
                    data={"order_no": "SO448120", "shipment": "PS1187203", "received": D(2026, 3, 13)}, tags=tag),
        "bol": Doc("bl-bol-04082026", "bol", "bol_vics", v, [po, po2], D(2026, 3, 12), lines,
                   links=[po, po2],
                   data={"bol": "04082026", "orders": [(po, 38, 358), (po2, 5, 41)], "pallets": 1,
                         "carrier_party": CARRIERS["keystone"], "commodity": "HAND TOOLS"},
                   tags=tag + ["multi-po", "id-looks-like-date"]),
        "pick": Doc("bl-pick-261104", "pick", "buyer_pick", v, [po], D(2026, 3, 13), lines,
                    data={"picker": "Gustavo"}, tags=tag + ["handwritten-date"], issues=["handwriting_unverified"]),
    }
    return [
        Source("bl-po", "packets/brightline/brightline-po-261104-00.pdf", [Part(docs["po"], SIDEWAYS)],
               "Buyer PO printed landscape, scanned sideways on a portrait sheet, received qty circled, RECEIVED stamp.",
               ["sideways-scan", "stamp", "circled-quantities"]),
        Source("bl-inv", "packets/brightline/brightline-invoice-SI552187.pdf", [Part(docs["inv"], OFFICE)],
               "Distributor invoice; 'Our Order No.' distractor; two backordered lines with blank extension; "
               "approval scribble over Bill To.", ["scanned", "scribble"]),
        Source("bl-pack", "packets/brightline/brightline-packing-list-261104-00.pdf", [Part(docs["pack"], OFFICE)],
               "'PACKING LIST BY ITEM'; Customer PO No. vs Sales Order No. vs Shipment No.; handwritten receipt.",
               ["scanned", "handwriting"]),
        Source("bl-bol", "packets/brightline/brightline-bol-04082026.pdf", [Part(docs["bol"], OFFICE)],
               "Straight BOL covering two POs; BOL number that looks like a date (04082026).",
               ["scanned", "multi-po"]),
        Source("bl-pick", "packets/brightline/brightline-picklist-261104-00.pdf", [Part(docs["pick"], OFFICE)],
               "Buyer monospace pick list; date only handwritten; picker name at bottom.",
               ["scanned", "handwriting", "monospace"]),
    ], docs


def packet_corvane():
    v = vendor("corvane")
    po = "261187-00"
    lines = make_lines("corvane", 4, "261187", big_qty=True)
    tag = ["packet", "vendor:corvane"]
    pick_lines = copy.deepcopy(lines)
    docs = {
        "po": Doc("cv-po-261187", "po", "buyer_po", v, [po], D(2026, 3, 2), lines, data={"terms": "NET 30"},
                  tags=tag + ["native-pdf", "landscape-page"]),
        "inv": Doc("cv-inv-2170391142", "invoice", "inv_material", v, [po], D(2026, 3, 24), lines,
                   data={"doc_id": "2170391142", "order_no": "2110320101", "ship_ref": "2140526301",
                         "pro": "OSW501741", "due": D(2026, 4, 23), "carrier": "KEYSTONE LTL"},
                   issues=["missing_pages"], tags=tag + ["page-x-of-y-gap", "label-distractor"]),
        "pack": Doc("cv-pack-2140526301", "packing", "pack_lots", v, [po], D(2026, 3, 24), lines,
                    data={"shipment": "2140526301", "order_no": "2110320101", "pro": "OSW501741",
                          "carrier": "Keystone LTL", "rows_per_page": 3}, tags=tag + ["lot-numbers", "barcode"]),
        "bol": Doc("cv-bol-cs10572052", "bol", "bol_branded", v, [po], D(2026, 3, 24), lines,
                   data={"bol": "CS10572052", "pro": "OSW501741", "delivery": "2140526301", "pallets": 14,
                         "carrier_party": CARRIERS["keystone"]}, tags=tag + ["barcode", "hazmat", "supplement-page"]),
        "pick": Doc("cv-pick-261187", "pick", "buyer_pick", v, [po], D(2026, 3, 25), pick_lines,
                    data={"qty_changes": [(4, 384)], "picker": "Tomas"},
                    issues=["handwriting_unverified", "handwritten_quantity_change"], tags=tag + ["qty-override"]),
        "pick2": Doc("cv-pick-261187-wave2", "pick", "buyer_pick", v, [po], D(2026, 3, 26), pick(lines, 2, 4),
                     data={"print_date": True, "picker": "Ana"}, tags=tag + ["second-pick-run"]),
    }
    return [
        Source("cv-po", "packets/corvane/corvane-po-261187-00.pdf", [Part(docs["po"], None)],
               "Buyer PO exported directly to PDF (text layer, landscape page).", ["native-pdf", "landscape-page"]),
        Source("cv-inv", "packets/corvane/corvane-invoice-2170391142.pdf", [Part(docs["inv"], OFFICE, drop=(3,))],
               "Manufacturer invoice printed 'Page 1 / 3' but the terms page was never scanned; "
               "Purchase Order Number vs Order Number vs Shipping Ref No.", ["scanned", "missing-page"]),
        Source("cv-pack", "packets/corvane/corvane-packing-list-2140526301.pdf", [Part(docs["pack"], OFFICE)],
               "Packing list with lot sub-rows, 'Purchaser's Ref' label, Delivery Number as shipment id.",
               ["scanned", "multi-page"]),
        Source("cv-bol", "packets/corvane/corvane-bol-CS10572052.pdf", [Part(docs["bol"], GRAY)],
               "Branded BOL with barcodes, freeze warning, receiving notes and a supplement page (gray JPEG scan).",
               ["gray-scan", "multi-page"]),
        Source("cv-pick", "packets/corvane/corvane-picklist-261187-00.pdf", [Part(docs["pick"], OFFICE)],
               "Short pick list with a handwritten quantity override (400 struck, 384 written).",
               ["scanned", "handwriting"]),
        Source("cv-pick2", "packets/corvane/corvane-picklist-261187-00-wave2.pdf", [Part(docs["pick2"], CLEAN)],
               "Second pick run for the same PO with a printed date.", ["scanned"]),
    ], docs


def packet_tessaline():
    v = vendor("tessaline")
    po = "261233-00"
    lines = make_lines("tessaline", 7, "261233", discounts=1)
    tag = ["packet", "vendor:tessaline"]
    docs = {
        "po": Doc("ts-po-261233", "po", "buyer_po", v, [po], D(2026, 3, 13), lines,
                  data={"program": "SPRING 2026 DEALER MARKET PROMO PO", "terms": "2% 75 DAYS", "fob": "PPD",
                        "instructions": "SCHEDULED DELIVERY FOR 3/20/26 -LW"}, tags=tag + ["program-name"]),
        "inv": Doc("ts-inv-1123276266", "invoice", "inv_edi", v, [po], D(2026, 3, 23), lines,
                   data={"doc_id": "1123276266", "po_date": D(2026, 3, 13), "ship_date": D(2026, 3, 23)},
                   tags=tag + ["edi-printout", "two-dates", "trailing-zero-trimmed"]),
        "pack": Doc("ts-pack-m039897325", "packing", "pack_landscape", v, [po], D(2026, 3, 20), lines,
                    data={"shipment": "M039897325", "order_no": "427214497", "pro": "1228145264",
                          "bol": "02875600039897325", "delivery": D(2026, 3, 25)},
                    tags=tag + ["a4", "dd.mm.yyyy", "hazmat-notes-page"]),
        "dr": Doc("ts-dr-1228145264", "unknown", "delivery_receipt", v, ["26123300"], D(2026, 3, 18), lines,
                  links=[po], data={"pro": "1228145264", "po_text": "26123300", "shipper_bl": "02875600039897325"},
                  issues=["unknown_type", "po_format_nonstandard"], tags=tag + ["carrier-document", "po-no-hyphen"]),
        "pick": Doc("ts-pick-261233", "pick", "buyer_pick", v, [po], D(2026, 3, 25), lines,
                    data={"picker": "JO"}, issues=["handwriting_unverified"], tags=tag),
        "pick2": Doc("ts-pick-261233-b", "pick", "buyer_pick", v, [po], D(2026, 3, 25), pick(lines, 4),
                     data={"print_date": True}, marks=False, tags=tag + ["no-annotations"]),
    }
    return [
        Source("ts-po", "packets/tessaline/tessaline-po-261233-00.pdf", [Part(docs["po"], SIDEWAYS)],
               "Promo-program PO scanned sideways; one 15% line discount.", ["sideways-scan"]),
        Source("ts-inv", "packets/tessaline/tessaline-invoice-1123276266.pdf", [Part(docs["inv"], None)],
               "EDI invoice printed from a browser to PDF: URL footer, two 'Date :' values (invoice vs PO), "
               "amounts printed without trailing zeros.", ["native-pdf", "browser-print"]),
        Source("ts-pack", "packets/tessaline/tessaline-packing-list-M039897325.pdf",
               [Part(docs["pack"], SIDEWAYS_R)],
               "A4 landscape logistics packing list scanned sideways; European dates; dangerous-goods page.",
               ["sideways-scan", "a4"]),
        Source("ts-dr", "packets/tessaline/tessaline-delivery-receipt-1228145264.pdf", [Part(docs["dr"], OFFICE)],
               "Carrier delivery receipt: not an onboarded type; prints the PO without its hyphen.",
               ["scanned", "unknown-type"]),
        Source("ts-pick", "packets/tessaline/tessaline-picklist-261233-00.pdf", [Part(docs["pick"], OFFICE)],
               "Pick list with handwritten date.", ["scanned"]),
        Source("ts-pick2", "packets/tessaline/tessaline-picklist-261233-00-b.pdf", [Part(docs["pick2"], CLEAN)],
               "Clean pick list without any handwriting.", ["scanned"]),
    ], docs


def packet_ashgrove():
    v = vendor("ashgrove")
    po = "261350-00"
    lines = make_lines("ashgrove", 135, "261350", discounts=0)
    tag = ["packet", "vendor:ashgrove"]
    inv_a = lines[:120]
    inv_b = copy.deepcopy(lines[120:])
    docs = {
        "po": Doc("ag-po-261350", "po", "buyer_po", v, [po], D(2026, 2, 23), lines,
                  data={"program": "SPRING 2026 DEALER MARKET PROMO PO", "terms": "2% 10TH PROX +30 DAYS",
                        "header_discount": "5", "rows_per_page": 18}, tags=tag + ["long-po", "header-discount"]),
        "inv_a": Doc("ag-inv-334296", "invoice", "inv_sales", v, [po], D(2026, 2, 26), inv_a,
                     data={"doc_id": "334296", "order_no": "302374", "due": D(2026, 5, 10), "rows_per_page": 34},
                     tags=tag + ["buying-group-payable-to", "multi-page-invoice"]),
        "inv_b": Doc("ag-inv-334297", "invoice", "inv_sales", v, [po], D(2026, 2, 27), inv_b,
                     data={"doc_id": "334297", "order_no": "302375", "due": D(2026, 5, 11), "scribble": False},
                     tags=tag + ["buying-group-payable-to"]),
        "pack": Doc("ag-pack-0342890", "packing", "pack_dotmatrix", v, [po], D(2026, 2, 26), lines,
                    data={"shipment": "0342890", "bol": "00000000000302374", "pro": "28913960911",
                          "carrier": "OLD HARBOR EXPRESS", "received": D(2026, 3, 4)},
                    tags=tag + ["dot-matrix", "leading-zero-id"]),
        "bol": Doc("ag-bol-302374", "bol", "bol_vics", v, [po], D(2026, 2, 26), lines,
                   data={"bol": "00000000000302374", "pro": "28913960911", "orders": [(po, 214, 2312)],
                         "pallets": 2, "fill_font": "cour", "carrier_party": CARRIERS["oldharbor"],
                         "commodity": "HAND TOOLS PALLETIZED",
                         "instructions": "SKID #1 48 X 41 X 80   SKID #2 48 X 40 X 67"},
                   tags=tag + ["leading-zero-id", "typewriter-fill"]),
        "pick": Doc("ag-pick-261350", "pick", "buyer_pick", v, [po], D(2026, 2, 25), pick(lines, 0, 120),
                    issues=["handwriting_unverified"], tags=tag + ["multi-page"]),
    }
    return [
        Source("ag-po", "packets/ashgrove/ashgrove-po-261350-00.pdf", [Part(docs["po"], SIDEWAYS)],
               "Eight-page, 135-line PO scanned sideways; 5% header discount; CONTINUED footers.",
               ["sideways-scan", "long-document"]),
        Source("ag-inv", "packets/ashgrove/ashgrove-invoices-261350-00.pdf",
               [Part(docs["inv_a"], OFFICE), Part(docs["inv_b"], OFFICE)],
               "Two invoices in one scan (4 + 1 pages) for the same PO; 'Payable To' is the buying group, "
               "not the vendor; Member PO # label.", ["scanned", "multi-document-file"]),
        Source("ag-pack", "packets/ashgrove/ashgrove-packing-list-261350-00.pdf", [Part(docs["pack"], DOTMATRIX)],
               "Dot-matrix order packing list printed landscape, scanned sideways, slightly blurred and faded; "
               "PO repeated on every line.", ["sideways-scan", "low-contrast", "long-document"]),
        Source("ag-bol", "packets/ashgrove/ashgrove-bol-302374.pdf", [Part(docs["bol"], OFFICE)],
               "Typewriter-filled BOL; BOL number with eleven leading zeros.", ["scanned"]),
        Source("ag-pick", "packets/ashgrove/ashgrove-picklist-261350-00.pdf", [Part(docs["pick"], OFFICE)],
               "Five-page pick list.", ["scanned", "multi-page"]),
    ], docs


def packet_fernhollow():
    v = vendor("fernhollow")
    po, printed = "261432-00", "261342-00"          # vendor transposed digits on its own paperwork
    lines = make_lines("fernhollow", 27, "261432", big_qty=True, backorders=1)
    tag = ["packet", "vendor:fernhollow"]
    docs = {
        "po": Doc("fh-po-261432", "po", "buyer_po", v, [po], D(2026, 3, 11), lines, data={"terms": "NET 30"},
                  tags=tag),
        "inv": Doc("fh-inv-155683", "invoice", "inv_grid", v, [printed], D(2026, 3, 21), lines, links=[po],
                   data={"doc_id": "155683", "order_no": "782972", "order_date": D(2026, 3, 11), "pro": "064-3295278",
                         "bol": "7829722", "ship_date": D(2026, 3, 21), "due": D(2026, 4, 20)},
                   issues=["po_mismatch_with_packet"], tags=tag + ["transposed-po"]),
        "pack": Doc("fh-pack-152148", "packing", "pack_slip", v, [printed], D(2026, 3, 20), lines, links=[po],
                    data={"shipment": "152148", "order_no": "782972", "order_date": D(2026, 3, 11)},
                    issues=["po_mismatch_with_packet"], tags=tag + ["transposed-po", "packing-slip-alias"]),
        "dr": Doc("fh-dr-0643295278", "unknown", "delivery_receipt", v, ["26143200"], D(2026, 3, 23), lines,
                  links=[po], data={"pro": "0643295278", "po_text": "26143200", "shipper_bl": "7829722", "pages": 2,
                                    "pieces": 12, "items": [("PT", "SAID TO CONTAIN", ""),
                                                            ("CT", "00346 CT ON SHIPPER WRAPPED SKIDS", ""),
                                                            ("CT", "HOSE GARDEN TUBING 91 CT", "2,811"),
                                                            ("CT", "SPRAYERS HANDHELD HANDOPERATED 90 CT", "1,488"),
                                                            ("CT", "COCKS OR VALVES ZINC 24 CT", "440"),
                                                            ("CT", "SPRINKLERS GARDEN LAWN NOI 5 CT", "446")]},
                  issues=["unknown_type", "po_format_nonstandard"], tags=tag + ["carrier-document"]),
        "pick": Doc("fh-pick-261432", "pick", "buyer_pick", v, [po], D(2026, 3, 20), lines,
                    data={"qty_changes": [(7, 600), (12, 84)], "picker": "Nirmala"},
                    issues=["handwriting_unverified", "handwritten_quantity_change"], tags=tag + ["heavy-annotation"]),
    }
    return [
        Source("fh-po", "packets/fernhollow/fernhollow-po-261432-00.pdf", [Part(docs["po"], SIDEWAYS)],
               "Two-page PO scanned sideways.", ["sideways-scan"]),
        Source("fh-inv", "packets/fernhollow/fernhollow-invoice-155683.pdf", [Part(docs["inv"], OFFICE)],
               "Lockbox invoice whose Customer P.O. Number is a digit transposition of the real PO.",
               ["scanned", "transposed-po"]),
        Source("fh-pack", "packets/fernhollow/fernhollow-packing-slip-152148.pdf", [Part(docs["pack"], OFFICE)],
               "'PACKING SLIP' (alias of Packing List) with the same transposed PO.", ["scanned"]),
        Source("fh-dr", "packets/fernhollow/fernhollow-delivery-receipt-0643295278.pdf", [Part(docs["dr"], OFFICE)],
               "Two-page carrier delivery receipt (CONTINUED NEXT PAGE).", ["scanned", "unknown-type"]),
        Source("fh-pick", "packets/fernhollow/fernhollow-picklist-261432-00.pdf", [Part(docs["pick"], CHEAP)],
               "Pick list with heavy annotations and handwritten quantity overrides, cheap 150 dpi scan.",
               ["scanned", "handwriting", "low-resolution"]),
    ], docs


def packet_northgate():
    v = vendor("northgate")
    po = "261477-00"
    lines = make_lines("northgate", 6, "261477", discounts=2)
    tag = ["packet", "vendor:northgate"]
    docs = {
        "po": Doc("ng-po-261477", "po", "buyer_po", v, [po], D(2026, 3, 3), lines, data={"terms": "NET 45"},
                  tags=tag + ["native-pdf"]),
        "inv": Doc("ng-inv-re2026-0412", "invoice", "inv_modern", v, [po], D(2026, 3, 24), lines,
                   data={"doc_id": "RE2026-0412", "order_no": "AB-55310", "delivery": "LS-77120"},
                   tags=tag + ["eur", "decimal-comma", "a4", "dd.mm.yyyy"]),
    }
    return [
        Source("ng-po", "packets/northgate/northgate-po-261477-00.pdf", [Part(docs["po"], None)],
               "Native buyer PO for an overseas vendor.", ["native-pdf"]),
        Source("ng-inv", "packets/northgate/northgate-invoice-RE2026-0412.pdf", [Part(docs["inv"], None)],
               "Native A4 EUR invoice, decimal comma, DD.MM.YYYY dates, 'Your order no.' label.",
               ["native-pdf", "a4", "eur"]),
    ], docs


# ---------------------------------------------------------------------------
# AP collection
# ---------------------------------------------------------------------------

def fb(doc_id, d, seq, consignee, items, weight, rate, fuel_pct, ref, **extra):
    base = money(Decimal(rate))
    fuel = money(base * Decimal(fuel_pct) / 100)
    return Doc(f"fb-{doc_id}", "freight_bill", "freight_bill", CARRIERS["oldharbor"], None, d,
               nature="Outbound Freight / LTL",
               data={"doc_id": doc_id, "seq": seq, "consignee": consignee, "items": items, "weight": weight,
                     "rate": rate, "base": str(base), "fuel_pct": fuel_pct, "total": str(base + fuel), "ref": ref,
                     **extra}, tags=["ap", "freight-bill"])


def fi(doc_id, d, po_header, po, consignee, detail, charges, weight, **extra):
    total = sum(Decimal(a) for _, a in charges)
    return Doc(f"fi-{doc_id}", "freight_invoice", "freight_invoice", CARRIERS["granite"], po, d,
               nature="Outbound Freight / LTL",
               data={"doc_id": doc_id, "po_header": po_header, "consignee": consignee, "detail": detail,
                     "charges": charges, "weight": weight, "total": str(total), **extra}, tags=["ap", "freight-invoice"])


def ap_docs():
    islands = [("THE PAINT DEPARTMENT", "63 A OLD SOUTH RD", "NANTUCKET ISLE, MA 02599"),
               ("ISLAND COLOR CENTER", "LAGOON POND ROAD", "VINEYARD COVE, MA 02598"),
               ("HARBORSIDE PAINT DEPT", "63A OLD SOUTH RD", "NANTUCKET ISLE, MA 02599")]
    bills = [
        fb("2242765", D(2026, 3, 20), 3, islands[0], [(1, "SK HARDWARE MATERIALS"), (0, "I/B PYLE 566537452")],
           497, "110.00", "39.00", "566537452"),
        fb("4576526", D(2026, 3, 16), 1, islands[1], [(1, "PT HARDWARE MATERIAL"), (0, "I/B 566493783")],
           495, "105.00", "36.00", "566493783"),
        fb("4575705", D(2026, 3, 12), 2, islands[2], [(2, "5 BXS UN1987 ALCOHOLS NOS 3 PG II"),
                                                      (1, "PLTD HARDWARE MATERIAL")],
           3034, "315.00", "36.00", "566416783"),
        fb("2242733", D(2026, 3, 20), 4, islands[0], [(2, "SK HARDWARE MATERIAL")], 1812, "210.00", "30.00",
           "566493383"),
        fb("4572246", D(2026, 3, 19), 5, islands[1], [(1, "PT HARDWARE MATERIAL")], 445, "105.00", "39.00",
           "566534202"),
        fb("4586715", D(2026, 3, 4), 6, islands[2], [(2, "BAX UN1263 PAINT RELATED MAT"), (1, "PLT HARDWARE")],
           1642, "110.00", "30.00", "566467333"),
    ]
    consignees = [("BETTER PAINT & PAPER", "785 RIVERSIDE ST", "FRAMHAM, MA 01799"),
                  ("CLARK PAINT & VARNISH CO INC", "966 UNION ST", "WEST SPRINGVALE, MA 01099"),
                  ("CROWN PAINT & HARDWARE", "1 SUMMER ST", "CHELMSFORD, MA 01899")]
    finv = [
        fi("566565682", D(2026, 4, 20), "261502-00", ["261502-00"], consignees[0],
           ["PO#: 261502-00", "NS", "1 PLT HARDWARE MATERIAL                   70   1206"],
           [("FREIGHT", "126.00"), ("PALLET RATING", "13.40"), ("33% FUEL SURCHARGE", "46.07")], 1206,
           po_anchor="PURCHASE ORDER #", bol="4018882-00"),
        fi("566568812", D(2026, 4, 20), "IN BODY", ["261511-00"], consignees[1],
           ["PO#: CN#: 261511-00", "1 HARDWARE BOXES", "UN1263, PAINT, 3, PG II"],
           [("FREIGHT", "126.48"), ("HAZARDOUS MATERIAL", "18.00"), ("33% FUEL SURCHARGE", "49.29")], 473,
           po_anchor="line detail 'PO#:' (header says IN BODY)", bol="IN BODY"),
        fi("566562740", D(2026, 4, 23), "IN BODY", ["261402-00", "261418-00", "261431-00"],
           ("DRIVE IN PAINT", "102 WASHINGTON ST", "CANTON, MA 02099"),
           ["BL#: 261402-00, 261418-00, 261431-00", "PO#: 261402-00 / 261418-00 / 261431-00",
            "1 HARDWARE MATERIAL                         70    675"],
           [("FREIGHT", "144.50"), ("LIFTGATE DELIVERY", "28.00"), ("33% FUEL SURCHARGE", "56.97")], 675,
           po_anchor="line detail 'PO#:' (header says IN BODY)", bol="IN BODY"),
        fi("566562741", D(2026, 4, 23), "IN BODY", None, consignees[2],
           ["CN: #10101", "1 HARDWARE MATERIAL                         70   1010"],
           [("FREIGHT", "144.50"), ("PALLET RATING", "13.40"), ("33% FUEL SURCHARGE", "52.11")], 1010,
           po_anchor="IN BODY (no PO in line detail)", bol="IN BODY"),
    ]
    finv[0].issues += []
    finv[1].issues += ["placeholder_po_resolved_from_body"]
    finv[1].tags += ["in-body-po"]
    finv[2].issues += ["placeholder_po_resolved_from_body"]
    finv[2].tags += ["in-body-po", "multi-po"]
    finv[3].issues += ["placeholder_po"]
    finv[3].tags += ["in-body-po"]
    finv[3].data["unavailable"] = {"PO_NUMBER": "header says IN BODY and line detail has no PO"}
    lift = AP_VENDORS["liftwell"]
    equip = [
        Doc(f"eq-{n}", "ap_invoice", "equipment_invoice", lift, None, d, nature="Equipment Maintenance",
            data={"doc_id": n, "agreement": ag, "due": d + timedelta(days=10), "period": d,
                  "units": units, "billing_label": label}, tags=["ap", "equipment-maintenance"])
        for n, d, ag, units, label in [
            ("182417597", D(2026, 4, 1), "RA43210", [("1A-4471", "ELECTRIC PALLET JACK", "116.00")], "Maintenance Billing"),
            ("182417596", D(2026, 4, 1), "RA43210", [("1A-4472", "WALKIE STACKER", "155.00"),
                                                     ("1A-4473", "WALKIE STACKER", "155.00")], "Maintenance Billing"),
            ("182417598", D(2026, 4, 1), "SVC-004417", [("6C-1180", "REACH TRUCK - SERVICE PLAN", "741.00")],
             "Service Plan Billing"),
            ("138441463", D(2026, 3, 1), "RA43307", [("2B-0091", "SIT-DOWN COUNTERBALANCE", "250.00"),
                                                     ("2B-0092", "SIT-DOWN COUNTERBALANCE", "250.00"),
                                                     ("2B-0093", "ORDER PICKER", "315.00"),
                                                     ("2B-0094", "ORDER PICKER", "315.00")], "Rental Billing"),
        ]]
    stone = AP_VENDORS["stoneway"]
    lease = []
    for n, d, count in [("T87599", D(2026, 2, 16), 9), ("T87935", D(2026, 2, 23), 1), ("RX0202", D(2026, 1, 26), 14),
                        ("T05244", D(2026, 2, 2), 4)]:
        memos = [(f"9599{k:02d}", f"BATL-A- 976919 - TOLL VIOLATION {k} PLATE 63-XRT IN THE STATE OF NY ON 2026-01-{10 + k % 18:02d}",
                  f"{(k * 7.31 + 3.5):.2f}") for k in range(1, count + 1)]
        lease.append(Doc(f"vl-{n}", "ap_invoice", "vehicle_lease_invoice", stone, None, d,
                         nature="Vehicle Lease / Miscellaneous Charges",
                         data={"doc_id": n, "memos": memos, "due": d + timedelta(days=10)},
                         tags=["ap", "vehicle-lease", "continuation-without-vendor"]))
    blue = AP_VENDORS["bluewater"]
    customs = []
    for n, d, entry, duties, ch in [
        ("0287146", D(2026, 4, 7), "930-0287146-3", "5093.29", [("ENTRY FEE", "150.00"), ("ISF", "35.00"), ("TEL/POSTAGE", "15.00")]),
        ("0293840", D(2026, 3, 30), "930-0293840-1", "14109.70", [("OCEAN FREIGHT CHARGES", "5843.00"), ("ENTRY FEE", "150.00"),
                                                                  ("ISF", "35.00"), ("CHASSIS", "65.00")]),
        ("0288161", D(2026, 4, 1), "930-0288161-6", "3127.36", [("MESSENGER SERVICES", "40.00"), ("ENTRY FEE", "150.00"),
                                                               ("CARTAGE", "1875.00"), ("ISF", "35.00")]),
        ("0281001", D(2026, 3, 16), "930-0281001-0", "0.00", [("ENTRY FEE", "150.00"), ("ISF", "35.00"), ("TEL/POSTAGE", "15.00")]),
    ]:
        customs.append(Doc(f"cb-{n}", "ap_invoice", "customs_invoice", blue, None, d, nature="Customs Brokerage",
                           data={"doc_id": n, "entry": entry, "duties": duties, "charges": ch,
                                 "vessel": "MSC FICTIONAL STAR V.026E", "origin": "China", "mbol": f"MEDU{n}410",
                                 "hbol": f"HLCU{n}22", "container": f"TGHU{n}7", "ci": f"HS-{n}-A, HS-{n}-B",
                                 "arrival": d - timedelta(days=6), "ach_date": d + timedelta(days=14)},
                           tags=["ap", "customs", "duties-separate"]))
    cloud = AP_VENDORS["cloudledger"]
    software = Doc("sw-inv-cl-2026-0331", "ap_invoice", "software_invoice", cloud, None, D(2026, 3, 31),
                   nature="Software Subscription",
                   data={"doc_id": "CL-2026-0331", "agreement": "SUB-00412", "period": "Apr 1, 2026 - Mar 31, 2027",
                         "due": D(2026, 4, 30), "items": [("CloudLedger AP Automation - annual seat", 12, "348.00"),
                                                          ("Document capture add-on (10k pages)", 1, "1200.00")]},
                   tags=["ap", "software-subscription", "native-pdf"])
    return bills, finv, equip, lease, customs, software


def ap_sources():
    bills, finv, equip, lease, customs, software = ap_docs()
    batch = [Part(bills[0], OFFICE)]
    batch.append(Shared([bills[1], bills[4]], OFFICE))
    batch.append(Part(bills[2], OFFICE))
    batch.append(Shared([bills[3], bills[5]], OFFICE))
    batch += [Part(d, OFFICE) for d in finv]
    batch += [Part(d, OFFICE) for d in equip]
    batch += [Part(lease[0], OFFICE), Blank("intentional", OFFICE, "'This page intentionally left blank' notice"),
              Part(lease[1], OFFICE), Blank("intentional", OFFICE, "'This page intentionally left blank' notice"),
              Part(lease[2], OFFICE), Part(lease[3], OFFICE),
              Blank("intentional", OFFICE, "'This page intentionally left blank' notice")]
    batch += [Part(d, OFFICE) for d in customs]
    return [
        Source("ap-batch", "batches/ap-multiple-invoices-one-scan.pdf", batch,
               "Mixed AP scan batch: freight bills (two per sheet on some pages), freight invoices with "
               "'IN BODY' POs, equipment maintenance, vehicle lease with vendor-less continuation pages and "
               "'intentionally left blank' sheets, customs brokerage with ACH duties.",
               ["batch", "ap", "shared-page", "continuation", "intentional-blank"]),
        Source("ap-software", "ap/cloudledger-invoice-CL-2026-0331.pdf", [Part(software, None)],
               "Emailed software subscription invoice (native PDF).", ["native-pdf", "ap"]),
        Source("ap-freight-bill", "ap/old-harbor-freight-bill-2242765.pdf", [Part(copy.deepcopy(bills[0]), CLEAN)],
               "Single freight bill scanned on its own (same document also appears in the AP batch).",
               ["scanned", "ap", "cross-file-duplicate"]),
    ]


# ---------------------------------------------------------------------------
# B. Batches
# ---------------------------------------------------------------------------

def renamed(doc, suffix):
    clone = copy.deepcopy(doc)
    clone.id = f"{doc.id}{suffix}"
    return clone


def batch_sources(packets):
    bl, cv, ts, ag, fh = packets
    s = []
    # Full packet in one scan, in the order a clerk would stack it.
    s.append(Source("packet-bl-ordered", "batches/brightline-packet-261104-00.pdf",
                    [Part(renamed(bl["po"], "@pkt"), SIDEWAYS), Part(renamed(bl["inv"], "@pkt"), OFFICE),
                     Part(renamed(bl["pack"], "@pkt"), OFFICE), Part(renamed(bl["bol"], "@pkt"), OFFICE),
                     Part(renamed(bl["pick"], "@pkt"), OFFICE)],
                    "Whole PO packet scanned as one file (PO, invoice, packing list, BOL, pick list).",
                    ["batch", "separation", "mixed-orientation"]))
    # Shuffled packet with duplex backs and a reversed page.
    parts = [Part(renamed(cv["inv"], "@mix"), OFFICE, drop=(3,), duplex=True),
             Part(renamed(cv["po"], "@mix"), OFFICE.with_(rotate=180)),
             Part(renamed(cv["pack"], "@mix"), OFFICE, duplex=True), Part(renamed(cv["bol"], "@mix"), OFFICE),
             Part(renamed(cv["pick"], "@mix"), OFFICE)]
    s.append(Source("packet-cv-shuffled", "batches/corvane-packet-shuffled-duplex.pdf", parts,
                    "Packet fed duplex (near-blank reverse sides) and out of order: packing list page 2 precedes "
                    "page 1, the BOL supplement is separated from its first page, one sheet is upside down.",
                    ["batch", "duplex", "out-of-order", "upside-down", "separation"],
                    order=[0, 1, 2, 3, 4, 7, 8, 5, 6, 9, 11, 10]))
    # Separator sheets between documents.
    s.append(Source("packet-ts-separators", "batches/tessaline-packet-with-separators.pdf",
                    [Part(renamed(ts["po"], "@sep"), SIDEWAYS), Separator(OFFICE), Part(renamed(ts["inv"], "@sep"), CLEAN),
                     Separator(OFFICE), Part(renamed(ts["pack"], "@sep"), SIDEWAYS_R), Separator(OFFICE),
                     Part(renamed(ts["dr"], "@sep"), OFFICE), Separator(OFFICE), Part(renamed(ts["pick"], "@sep"), OFFICE)],
                    "Packet with patch-code separator sheets between documents.", ["batch", "separator-sheets"]))
    # Mixed vector + raster pages in one PDF.
    s.append(Source("mixed-vector-raster", "batches/mixed-native-and-scanned-pages.pdf",
                    [Part(renamed(cv["po"], "@mixed"), None), Part(renamed(cv["inv"], "@mixed"), None),
                     Part(renamed(cv["pack"], "@mixed"), OFFICE), Part(renamed(cv["bol"], "@mixed"), None,
                                                                         page_scans={2: GRAY})],
                    "One PDF mixing native text pages and scanned image pages, including inside one document "
                    "(BOL page 1 native, page 2 scanned).", ["batch", "mixed-text-layer"]))
    return s


def max_batch_sources():
    """200 pages (lab limit, accepted) and 201 pages (rejected)."""
    parts = []
    vendors = ["brightline", "corvane", "tessaline", "ashgrove", "fernhollow"]
    layouts = {"brightline": ("inv_classic", "pack_summary"), "corvane": ("inv_material", "pack_lots"),
               "tessaline": ("inv_edi", "pack_landscape"), "ashgrove": ("inv_sales", "pack_dotmatrix"),
               "fernhollow": ("inv_grid", "pack_slip")}
    k = 0
    while k < 24:
        key = vendors[k % 5]
        v = VENDORS[key]
        po = f"2700{k:02d}-00"
        lines = make_lines(key, 4 + (k * 7) % 19, f"max-{k}", backorders=k % 2)
        d = D(2026, 1, 5) + timedelta(days=k * 3)
        inv_layout, pack_layout = layouts[key]
        common = {"order_no": f"SO7{k:04d}", "shipment": f"SH9{k:05d}", "pro": f"PRO{k:07d}", "bol": f"BL{k:06d}",
                  "doc_id": f"INV-{k:05d}", "terms_page": False}
        parts.append(Part(Doc(f"max-po-{po}", "po", "buyer_po", v, [po], d, lines), CLEAN if k % 4 == 0 else None))
        parts.append(Part(Doc(f"max-inv-{po}", "invoice", inv_layout, v, [po], d + timedelta(days=9), lines,
                              data=dict(common)), None))
        parts.append(Part(Doc(f"max-pack-{po}", "packing", pack_layout, v, [po], d + timedelta(days=8), lines,
                              data=dict(common)), CLEAN if k % 3 == 0 else None))
        parts.append(Part(Doc(f"max-bol-{po}", "bol", "bol_vics", v, [po], d + timedelta(days=8), lines,
                              data=dict(common, barcodes=False)), None))
        k += 1
    return parts


# ---------------------------------------------------------------------------
# C. Scan quality ladder (same document, many captures)
# ---------------------------------------------------------------------------

def quality_sources(bl):
    inv = bl["inv"]
    ladder = [
        ("q00-native", None, "Native PDF with text layer (no scan)."),
        ("q01-clean-300dpi", Scan(dpi=300, mode="bw", noise=0.0001, edge=False), "300 dpi clean bilevel scan."),
        ("q02-office-200dpi", OFFICE, "200 dpi office copier scan, slight skew, scanner edge."),
        ("q03-gray-150dpi-jpeg", GRAY, "150 dpi grayscale JPEG scan."),
        ("q04-color-200dpi", Scan(dpi=200, mode="color", skew=0.2, jpeg=60), "200 dpi color scan (blue ink)."),
        ("q05-low-100dpi", Scan(dpi=100, mode="bw", noise=0.001), "100 dpi bilevel - below OCR comfort."),
        ("q06-skew-3deg", OFFICE.with_(skew=3.0), "Fed crooked: 3 degree skew."),
        ("q07-skew-neg7deg", OFFICE.with_(skew=-7.0), "Badly fed: -7 degree skew."),
        ("q08-upside-down", OFFICE.with_(rotate=180), "Sheet fed upside down."),
        ("q09-sideways-90", OFFICE.with_(rotate=90), "Portrait sheet scanned sideways (90 cw)."),
        ("q10-faded", LIGHT, "Faded toner / low contrast."),
        ("q11-speckle", OFFICE.with_(noise=0.012), "Heavy speckle noise."),
        ("q12-blurred", OFFICE.with_(blur=1.6), "Out-of-focus / blurred."),
        ("q13-fax", Scan(dpi=200, mode="bw", fax=True, noise=0.002, skew=0.6), "Fax: header line, halved vertical resolution."),
        ("q14-stain-holes-bleed", OFFICE.with_(stain=True, holes=True, bleed=True), "Coffee ring, punch holes, show-through."),
        ("q15-ocr-layer-clean", CLEAN.with_(ocr="clean"), "Scanner-made searchable PDF: image plus accurate hidden text."),
        ("q16-ocr-layer-noisy", OFFICE.with_(ocr="noisy", skew=0.0), "Searchable PDF whose hidden OCR text has errors (0/O, 1/l, 5/S...)."),
        ("q17-no-marks", CLEAN.with_(marks=False), "Same scan without any handwriting (control)."),
    ]
    sources = []
    for sid, scan, text in ladder:
        doc = renamed(inv, f"@{sid}")
        sources.append(Source(f"quality-{sid}", f"quality/brightline-invoice-{sid}.pdf", [Part(doc, scan)],
                              f"Quality ladder: {text}", ["quality-ladder", sid.split("-", 1)[1]]))
    po = renamed(bl["po"], "@q-pdf-rotate")
    sources.append(Source("quality-q18-pdf-rotate", "quality/brightline-po-q18-native-rotate-90.pdf",
                          [Part(po, None, pdf_rotate={1: 90, 2: 90})],
                          "Native landscape PO pages carrying a /Rotate 90 page attribute.",
                          ["quality-ladder", "pdf-rotate-attribute"]))
    return sources


# ---------------------------------------------------------------------------
# D. Formats and page sizes
# ---------------------------------------------------------------------------

def format_sources(packets):
    bl, cv, ts, ag, fh = packets
    s = []
    s.append(Source("fmt-png-bol", "formats/bill-of-lading-04082026.png", [Part(renamed(bl["bol"], "@png"), OFFICE)],
                    "Single BOL saved as a PNG image (Paperless accepts it; the lab intake accepts PDF only).",
                    ["image-format", "png"], fmt="png", intake=("reject", "lab intake accepts PDF only")))
    s.append(Source("fmt-jpeg-photo", "formats/phone-photo-packing-slip-152148.jpg",
                    [Part(renamed(fh["pack"], "@jpg"), Scan(dpi=110, mode="color", photo=True), drop=(2,))],
                    "Phone photo of a packing slip on a desk: perspective, shadow, background.",
                    ["image-format", "jpeg", "photo"], fmt="jpeg", intake=("reject", "lab intake accepts PDF only")))
    s.append(Source("fmt-tiff-g4", "formats/packing-list-2140526301-g4.tiff", [Part(renamed(cv["pack"], "@tif"), OFFICE)],
                    "Multi-page CCITT Group 4 TIFF from a network scanner.", ["image-format", "tiff", "multi-page"],
                    fmt="tiff", intake=("reject", "lab intake accepts PDF only")))
    s.append(Source("fmt-tiff-gray", "formats/delivery-receipt-1228145264-lzw.tiff", [Part(renamed(ts["dr"], "@tif"), GRAY.with_(jpeg=0))],
                    "Single-page grayscale LZW TIFF.", ["image-format", "tiff"], fmt="tiff",
                    intake=("reject", "lab intake accepts PDF only")))
    v = VENDORS["ashgrove"]
    lines = make_lines("ashgrove", 70, "legal-261366")
    s.append(Source("size-legal", "formats/ashgrove-invoice-legal-334512.pdf",
                    [Part(Doc("ag-inv-334512-legal", "invoice", "inv_sales", v, ["261366-00"], D(2026, 3, 9), lines,
                              data={"doc_id": "334512", "order_no": "302511", "page_size": LEGAL, "rows_per_page": 50},
                              tags=["legal-size"]), CLEAN)],
                    "US Legal (8.5x14) invoice pages.", ["page-size", "legal"]))
    # Mixed page sizes in one PDF: Letter PO, A4 invoice, tabloid BOL.
    vn = VENDORS["northgate"]
    nl = make_lines("northgate", 3, "mixed-size")
    s.append(Source("size-mixed", "formats/mixed-page-sizes.pdf",
                    [Part(Doc("ng-po-261480", "po", "buyer_po", vn, ["261480-00"], D(2026, 3, 5), nl), None),
                     Part(Doc("ng-inv-re2026-0420", "invoice", "inv_modern", vn, ["261480-00"], D(2026, 3, 27), nl,
                              data={"doc_id": "RE2026-0420", "order_no": "AB-55390"}), None),
                     Part(Doc("ng-bol-ngx88120", "bol", "bol_vics", vn, ["261480-00"], D(2026, 3, 20), nl,
                              data={"bol": "NGX88120", "page_size": TABLOID, "carrier_party": CARRIERS["granite"]}), None)],
                    "Letter landscape, A4 portrait and Tabloid pages in one file.", ["page-size", "mixed-sizes", "a4", "tabloid"]))
    return s


# ---------------------------------------------------------------------------
# E. Identifier, label, date and amount variants
# ---------------------------------------------------------------------------

def identifier_sources():
    s = []
    v = VENDORS["brightline"]
    # Near-miss identifiers for exact vs partial search.
    near = ["260012-00", "260012-01", "260120-00", "600120-00", "026001-20", "260012-10", "126001-20", "004417-00"]
    parts = []
    for k, po in enumerate(near):
        lines = make_lines("brightline", 2, f"near-{po}")
        parts.append(Part(Doc(f"near-pack-{po}", "packing", "pack_summary", v, [po], D(2026, 3, 1) + timedelta(days=k),
                              lines, data={"order_no": f"SO5{k:05d}", "shipment": f"PS{po.replace('-', '')}",
                                           "receiver": "Dee"}, tags=["near-miss-id"]), None))
    s.append(Source("ids-near-miss", "identifiers/near-miss-po-numbers.pdf", parts,
                    "Eight packing lists whose POs differ by suffix, transposition, shifted hyphen or leading zero "
                    "(260012-00 vs 260012-01, 026001-20, 004417-00...). Exact search must return exactly one each.",
                    ["search-precision", "leading-zero-id", "suffix-release"]))
    # Same PO, two shipments + backorder release.
    vc = VENDORS["corvane"]
    lines = make_lines("corvane", 5, "261590", backorders=2)
    first = copy.deepcopy(lines)
    second = [l for l in copy.deepcopy(lines) if l.backordered]
    for l in second:
        l.shipped, l.backordered = l.backordered, Decimal(0)
    s.append(Source("ids-two-shipments", "identifiers/same-po-two-shipments-and-release.pdf",
                    [Part(Doc("cv-pack-2140600001", "packing", "pack_lots", vc, ["261590-00"], D(2026, 3, 10), first,
                              data={"shipment": "2140600001", "order_no": "2110400100", "pro": "OSW600001"}), CLEAN),
                     Part(Doc("cv-pack-2140600002", "packing", "pack_lots", vc, ["261590-00"], D(2026, 3, 19), second,
                              data={"shipment": "2140600002", "order_no": "2110400100", "pro": "OSW600002"}), CLEAN),
                     Part(Doc("cv-inv-2170400201", "invoice", "inv_material", vc, ["261590-01"], D(2026, 3, 19), second,
                              data={"doc_id": "2170400201", "order_no": "2110400100", "ship_ref": "2140600002",
                                    "pro": "OSW600002", "terms_page": False}, tags=["release-suffix"]), CLEAN)],
                    "Two packing lists for one PO distinguished only by shipment number, then an invoice for the "
                    "backorder release 261590-01.", ["multi-shipment", "suffix-release"]))
    # Label zoo: one-page invoices whose only PO label differs; dates and amounts in many formats.
    vn = VENDORS["northgate"]
    zoo = [
        ("inv_modern", "Your order no.:", "dd.mm.yyyy", "eu"), ("inv_modern", "Your order no.:", "iso", "us"),
        ("inv_modern", "Your order no.:", "long", "plain"), ("inv_modern", "Your order no.:", "dd-mon-yy", "us"),
    ]
    zparts = []
    for k, (layout, _, fmt, style) in enumerate(zoo):
        lines = make_lines("northgate", 3, f"zoo-{k}")
        zparts.append(Part(Doc(f"zoo-inv-{k}", "invoice", layout, vn, [f"26170{k}-00"], D(2026, 3, 2 + k * 5), lines,
                               data={"doc_id": f"RE2026-07{k:02d}", "order_no": f"AB-7{k:04d}", "date_fmt": fmt,
                                     "amount_style": style, "currency": "EUR" if style == "eu" else "USD",
                                     "page_size": LETTER if style != "eu" else A4},
                               tags=[f"date-{fmt}", f"amount-{style}"]), None))
    s.append(Source("ids-format-zoo", "identifiers/date-and-amount-formats.pdf", zparts,
                    "Same invoice layout with dates as DD.MM.YYYY, ISO, 'March 7, 2026', '12-Mar-26' and amounts "
                    "with decimal comma, plain and US grouping; EUR vs USD.", ["date-formats", "amount-formats"]))
    # PO label variants across layouts (single small documents).
    lv = []
    lbl_lines = make_lines("fernhollow", 3, "labels")
    for k, (layout, vkey, kind, label) in enumerate([
        ("inv_classic", "brightline", "invoice", "P.O. Number:"), ("inv_material", "corvane", "invoice", "Purchase Order Number:"),
        ("inv_edi", "tessaline", "invoice", "Purchase Order Number :"), ("inv_sales", "ashgrove", "invoice", "Member PO #:"),
        ("inv_grid", "fernhollow", "invoice", "Customer P.O. Number"), ("pack_summary", "brightline", "packing", "Customer PO No."),
        ("pack_lots", "corvane", "packing", "Purchaser's Ref:"), ("pack_landscape", "tessaline", "packing", "Cust. PO Number :"),
        ("pack_dotmatrix", "ashgrove", "packing", "PO#"), ("pack_slip", "fernhollow", "packing", "PO #:"),
        ("bol_vics", "brightline", "bol", "CUSTOMER ORDER NUMBER"), ("bol_branded", "corvane", "bol", "Customer Order Number:"),
    ]):
        po = f"2618{k:02d}-00"
        lines = make_lines(vkey, 3, f"label-{k}")
        lv.append(Part(Doc(f"label-{kind}-{k:02d}", kind, layout, VENDORS[vkey], [po], D(2026, 3, 1) + timedelta(days=k), lines,
                           data={"doc_id": f"LBL{k:04d}", "order_no": f"77{k:05d}", "shipment": f"S{po[:6]}{k}",
                                 "bol": f"B{po[:6]}{k:02d}", "pro": f"P{k:08d}", "terms_page": False,
                                 "supplement": False, "rows_per_page": 6},
                           tags=["label-variant", f"po-label:{label}"]), None))
    s.append(Source("ids-label-variants", "identifiers/po-label-variants.pdf", lv,
                    "Twelve native documents, one per PO label in use (P.O. Number, Purchase Order Number, Member PO #, "
                    "Customer P.O. Number, Customer PO No., Purchaser's Ref, Cust. PO Number, PO#, PO #, CUSTOMER ORDER "
                    "NUMBER...). Each sits beside a distractor (order/sales/delivery number).",
                    ["label-discrimination", "native-pdf"]))
    # Multi-PO invoice (grouped positions).
    ml = make_lines("northgate", 7, "multi-po-inv")
    groups = [("261477-00", ml[:3]), ("261490-00", ml[3:5]), ("261501-00", ml[5:])]
    s.append(Source("ids-multi-po-invoice", "identifiers/invoice-three-pos.pdf",
                    [Part(Doc("ng-inv-re2026-0450", "invoice", "inv_modern", vn, ["261477-00", "261490-00", "261501-00"],
                              D(2026, 3, 30), ml, data={"doc_id": "RE2026-0450", "order_no": "AB-55400", "po_groups": groups},
                              tags=["multi-po"]), OFFICE)],
                    "One invoice whose positions are grouped under three different 'Your order no.' headings.",
                    ["multi-po", "scanned"]))
    return s


# ---------------------------------------------------------------------------
# F. Row stress
# ---------------------------------------------------------------------------

def row_sources():
    s = []
    v = VENDORS["brightline"]
    big = make_lines("brightline", 120, "rows-120", discounts=9, backorders=7)
    s.append(Source("rows-120-line-invoice", "rows/brightline-invoice-120-lines.pdf",
                    [Part(Doc("bl-inv-si560001", "invoice", "inv_classic", v, ["261620-00"], D(2026, 3, 18), big,
                              data={"doc_id": "SI560001", "order_no": "SO450001", "rows_per_page": 30, "freight": "86.40"},
                              tags=["many-rows", "freight-line", "line-discounts"]), CLEAN)],
                    "120 rows over four pages with repeated column headers, line discounts, backorders (blank "
                    "extensions) and a freight charge that is not a row.", ["row-completeness", "multi-page"]))
    one = make_lines("corvane", 1, "rows-1")
    s.append(Source("rows-single-line", "rows/corvane-invoice-single-line.pdf",
                    [Part(Doc("cv-inv-2170400999", "invoice", "inv_material", VENDORS["corvane"], ["261630-00"], D(2026, 3, 20),
                              one, data={"doc_id": "2170400999", "order_no": "2110400999", "terms_page": False}), None)],
                    "Single-row invoice, native PDF.", ["row-completeness"]))
    precise = make_lines("northgate", 8, "rows-precise", discounts=4)
    for k, line in enumerate(precise):
        line.price = Decimal(["1.2345", "0.0049", "12345.6789", "0.5000", "3.3333", "7.0001", "99.9999", "0.0100"][k])
        line.ordered = line.shipped = Decimal(["2.5", "10000", "1", "3", "3", "7", "1", "12345"][k])
    s.append(Source("rows-precision", "rows/northgate-invoice-4dp-prices.pdf",
                    [Part(Doc("ng-inv-re2026-0500", "invoice", "inv_modern", VENDORS["northgate"], ["261640-00"],
                              D(2026, 3, 21), precise, data={"doc_id": "RE2026-0500", "order_no": "AB-56000",
                                                             "amount_style": "us", "currency": "USD"},
                              tags=["four-decimal-prices", "fractional-quantity"]), None)],
                    "Four-decimal unit prices, fractional quantity 2.5, tiny 0.0049 price and 12,345 quantity.",
                    ["decimal-precision"]))
    po_lines = make_lines("ashgrove", 1, "po-one")
    s.append(Source("rows-po-one-line", "rows/ashgrove-po-one-line.pdf",
                    [Part(Doc("ag-po-261650", "po", "buyer_po", VENDORS["ashgrove"], ["261650-00"], D(2026, 3, 22), po_lines), OFFICE.with_(rotate=270))],
                    "One-line PO (sideways scan).", ["row-completeness"]))
    return s


# ---------------------------------------------------------------------------
# G. Exceptions
# ---------------------------------------------------------------------------

def exception_sources(packets):
    bl, cv, ts, ag, fh = packets
    s = []
    vb = VENDORS["brightline"]
    ol = make_lines("brightline", 5, "overstock")
    s.append(Source("exc-overstock", "exceptions/overstock-sheets.pdf",
                    [Part(Doc("os-typed-261104", "overstock", "buyer_overstock", vb, ["261104-00"], D(2026, 3, 14), ol,
                              tags=["overstock"]), OFFICE),
                     Part(Doc("os-handwritten-261187", "overstock", "buyer_overstock", VENDORS["corvane"], ["261187-00"],
                              D(2026, 3, 26), make_lines("corvane", 2, "os2"), data={"po_mode": "handwritten", "typed_date": False},
                              issues=["handwriting_unverified"], tags=["overstock", "handwritten-po"]), OFFICE),
                     Part(Doc("os-blank-po", "overstock", "buyer_overstock", VENDORS["fernhollow"], None, D(2026, 3, 22),
                              make_lines("fernhollow", 3, "os3"), links=[], data={"po_mode": "blank", "vendor_typed": False},
                              issues=["missing_required_po", "handwriting_unverified"],
                              tags=["overstock", "blank-po"]), OFFICE)],
                    "Overstock sheets: typed PO, handwritten PO and date, blank PO with handwritten vendor.",
                    ["six-type-coverage", "handwriting", "missing-po"]))
    # Pages out of order inside a document and a duplicate feed.
    inv = renamed(ag["inv_a"], "@ooo")
    s.append(Source("exc-out-of-order", "exceptions/invoice-pages-out-of-order-and-duplicated.pdf",
                    [Part(inv, OFFICE), Repeat(inv.id, 2)],
                    "Four-page invoice scanned 1,3,2,4 with page 2 fed twice.",
                    ["out-of-order", "duplicate-page"], order=[0, 2, 1, 4, 3]))
    inv.issues += ["page_out_of_order", "duplicate_page"]
    # Missing first page: continuation pages only.
    orphan = renamed(ag["inv_a"], "@orphan")
    orphan.issues += ["missing_pages"]
    s.append(Source("exc-orphan-continuation", "exceptions/invoice-continuation-pages-only.pdf",
                    [Part(orphan, OFFICE, drop=(1,))],
                    "Only pages 2-4 of a 4-page invoice; the page carrying the headers is missing (headers repeat on "
                    "continuation pages in this layout, so they remain recoverable).",
                    ["missing-page", "continuation"]))
    # Unknown documents.
    vs = Doc("unk-statement-bl", "unknown", "vendor_statement", vb, None, D(2026, 3, 31), [],
             links=[], data={"entries": [("SI552187", "261104-00", "1468.85"), ("SI552301", "261099-00", "212.40"),
                                         ("SI551870", "260950-00", "980.00"), ("CM55120", "261104-00", "-38.50")],
                             "unavailable": {"PO_NUMBER": "statement lists many POs; not a document for one PO"}},
             issues=["unknown_type"], tags=["unknown", "many-po-references"])
    coa = Doc("unk-coa-cv", "unknown", "cert_analysis", VENDORS["corvane"], ["261187-00"], D(2026, 3, 18),
              make_lines("corvane", 1, "coa"), issues=["unknown_type"], tags=["unknown"])
    fax = Doc("unk-fax-ts", "unknown", "fax_cover", VENDORS["tessaline"], None, D(2026, 3, 19), [], links=["261233-00"],
              data={"re": "PO 261233-00 - revised ship date", "unavailable": {"PO_NUMBER": "mentioned only in free text"}},
              issues=["unknown_type"], tags=["unknown", "po-in-free-text"])
    s.append(Source("exc-unknown", "exceptions/unknown-document-types.pdf",
                    [Part(vs, OFFICE), Part(coa, None), Part(fax, Scan(dpi=200, mode="bw", fax=True, noise=0.002))],
                    "Vendor statement (many POs), certificate of analysis, fax cover: none is an onboarded type.",
                    ["unknown-type"]))
    # Credit note.
    cl = make_lines("northgate", 2, "credit")
    s.append(Source("exc-credit-note", "exceptions/northgate-credit-note.pdf",
                    [Part(Doc("ng-cn-gs2026-0031", "invoice", "inv_modern", VENDORS["northgate"], ["261477-00"],
                              D(2026, 4, 2), cl, data={"doc_id": "GS2026-0031", "credit": True, "ref_invoice": "RE2026-0412",
                                                       "order_no": "AB-55310"}, issues=["credit_note"],
                              tags=["negative-amounts"]), None)],
                    "Credit note: negative line and total amounts referencing an earlier invoice.",
                    ["negative-amounts"]))
    # Arithmetic discrepancy: printed total disagrees with lines.
    al = make_lines("fernhollow", 4, "arith")
    bad = Doc("fh-inv-155990", "invoice", "inv_grid", VENDORS["fernhollow"], ["261690-00"], D(2026, 3, 28), al,
              data={"doc_id": "155990", "order_no": "783100", "freight": "0", "inv_discount": "-25.00", "pro": "064-3300011",
                    "bol": "7830001"}, issues=["arithmetic_discrepancy"], tags=["total-mismatch"])
    s.append(Source("exc-arithmetic", "exceptions/invoice-total-does-not-foot.pdf", [Part(bad, OFFICE)],
                    "Invoice whose Total Invoice is 25.00 more than Sub Total + Freight + Tax.",
                    ["arithmetic"]))
    # Self-organization only (no vendor on a buyer pick list header).
    self_pick = Doc("pick-self-only", "pick", "buyer_pick", VENDORS["brightline"], ["261104-00"], D(2026, 3, 13),
                    make_lines("brightline", 4, "self"), data={"print_date": True}, issues=[], tags=["buyer-form"])
    s.append(Source("exc-pick-printed", "exceptions/picklist-printed-date-clean.pdf", [Part(self_pick, None)],
                    "Native pick list (printed date, no handwriting) - control for the handwritten variants.",
                    ["native-pdf"]))
    return s


# ---------------------------------------------------------------------------
# H. Intake edge cases
# ---------------------------------------------------------------------------

def intake_sources(bl):
    s = []
    inv = bl["inv"]
    for sid, corrupt, reason, text in [
        ("encrypted-user", "encrypt-user", "Encrypted PDF", "AES-256 with an open password (password: validation)."),
        ("encrypted-owner", "encrypt-owner", "Encrypted PDF", "Opens without a password but carries owner restrictions."),
        ("truncated", "truncate", None, "Upload cut off at 55% of its bytes (MuPDF repairs it; the page is blank)."),
        ("zero-bytes", "zero", "Unreadable PDF", "Empty file with a .pdf name."),
        ("not-a-pdf", "not-pdf", "Expected a nonempty PDF", "HTML page saved with a .pdf extension."),
    ]:
        s.append(Source(f"intake-{sid}", f"intake/{sid}.pdf", [Part(renamed(inv, f"@{sid}"), CLEAN)],
                        f"Intake edge case: {text}", ["intake-rejection" if reason else "intake-repair"], corrupt=corrupt,
                        intake=("reject", reason) if reason else ("accept", None)))
    s.append(Source("intake-broken-xref", "intake/broken-xref-repairable.pdf", [Part(renamed(inv, "@xref"), None)],
                    "startxref keyword damaged; MuPDF repairs the file on open (accepted).",
                    ["intake-repair"], corrupt="broken-xref"))
    return s


# ---------------------------------------------------------------------------
# I. Duplicates and versions
# ---------------------------------------------------------------------------

def duplicate_sources(packets):
    bl, cv, ts, ag, fh = packets
    s = []
    s.append(Source("dup-rescan", "duplicates/brightline-picklist-261104-00-rescan.pdf",
                    [Part(renamed(bl["pick"], "@rescan"), CHEAP)],
                    "Second scan of the same annotated pick list (different bytes, same content).",
                    ["duplicate-version", "rescan"]))
    clean = renamed(bl["pick"], "@clean")
    clean.issues = []
    s.append(Source("dup-unannotated", "duplicates/brightline-picklist-261104-00-before-picking.pdf",
                    [Part(clean, CLEAN.with_(marks=False))],
                    "The pick list as printed, before anyone wrote on it (version without annotations).",
                    ["duplicate-version", "annotation-variant"]))
    return s


# ---------------------------------------------------------------------------

def all_sources():
    pa, bl = packet_brightline()
    pb, cv = packet_corvane()
    pc, ts = packet_tessaline()
    pd, ag = packet_ashgrove()
    pe, fh = packet_fernhollow()
    pf, ng = packet_northgate()
    packets = (bl, cv, ts, ag, fh)
    sources = pa + pb + pc + pd + pe + pf + ap_sources()
    sources += batch_sources(packets)
    sources += quality_sources(bl)
    sources += format_sources(packets)
    sources += identifier_sources()
    sources += row_sources()
    sources += exception_sources(packets)
    sources += intake_sources(bl)
    sources += duplicate_sources(packets)
    return sources, max_batch_sources()
