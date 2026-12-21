"""Fictional parties, line-item generation and ground-truth field helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import random

# ---------------------------------------------------------------------------
# Ground-truth contract (kept in step with phase1/fixture_manifest.py)
# ---------------------------------------------------------------------------

PO_COMMON = ["PO_NUMBER", "DOC_TYPE", "VENDOR_NAME", "DOC_DATE"]
PO_TYPES = {
    "Purchase Order": ["TOTAL_AMOUNT"],
    "Invoice": ["DOC_ID", "TOTAL_AMOUNT"],
    "Packing List": ["SHIPMENT_NO"],
    "Bill of Lading": ["BOL_NUMBER"],
    "Pick List": [],
    "Overstock Sheet": [],
}
AP_COMMON = ["VENDOR_NAME", "DOC_TYPE", "DOC_NATURE", "DOC_ID", "DOC_DATE", "AMOUNT_DUE"]
AP_TYPES = {
    "Freight Bill": [],
    "Freight Invoice": ["PO_NUMBER"],
    "Invoice": [],
}
AP_NATURES = {
    "Outbound Freight / LTL": [],
    "Software Subscription": ["AGREEMENT_NO"],
    "Equipment Maintenance": ["AGREEMENT_NO"],
    "Vehicle Lease / Miscellaneous Charges": [],
    "Customs Brokerage": ["ENTRY_NO", "DUTIES_ACH_AMOUNT"],
}
DECIMAL_CELLS = {
    "ordered_quantity", "picked_quantity", "shipped_quantity",
    "backordered_quantity", "invoiced_quantity", "received_quantity",
    "unit_price", "discount_percent", "discount_amount", "line_amount", "line_weight",
}
CELLS = sorted(DECIMAL_CELLS | {
    "line_number", "internal_product_number", "vendor_item_number",
    "description", "uom", "bin_location", "currency",
})
CENT = Decimal("0.01")


def required_headers(collection, doc_type, nature=None):
    if collection == "ap":
        extra = AP_TYPES.get(doc_type, [])
        if doc_type == "Invoice":
            extra = AP_NATURES.get(nature, [])
        return AP_COMMON + extra
    return PO_COMMON + PO_TYPES.get(doc_type, [])


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def rng_for(*parts):
    digest = hashlib.sha256("/".join(map(str, parts)).encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


# ---------------------------------------------------------------------------
# Fictional universe
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Party:
    key: str
    name: str                 # canonical VENDOR_NAME
    printed: str              # how the party prints its own name
    address: tuple
    phone: str = "555-0100"
    vendor_no: str = ""
    extra: dict = field(default_factory=dict)


BUYER = Party(
    "buyer", "Harbor Point Coatings Supply", "HARBOR POINT COATINGS SUPPLY",
    ("12 LIGHTHOUSE WAY", "PORT KENDALL, NY 11999-0412"), "555-0142",
    extra={"short": "HPCS", "long": "HARBOR POINT COATINGS SUPPLY CORP. OF AMERICA",
           "warehouse": "WAREHOUSE", "email": "receiving@hpcs.example"},
)

VENDORS = {
    "brightline": Party("brightline", "Brightline Hand Tools", "Brightline Hand Tools, Inc.",
                        ("1840 Quarry Road", "Alder Falls, NY 10901"), "555-0118", "104210",
                        {"remit": ("BRIGHTLINE HAND TOOLS, INC.", "P.O. BOX 4410", "ALDER FALLS, NY 10901")}),
    "corvane": Party("corvane", "Corvane Adhesives", "Corvane Adhesives, Inc.",
                     ("2207 Industrial Parkway", "Milbrook, WI 53999"), "555-0127", "106615",
                     {"dc": ("CORVANE NORTHEAST DISTRIBUTION", "88 Depot Lane", "Westfield Gap, NJ 08999")}),
    "tessaline": Party("tessaline", "Tessaline Sealants", "Tessaline Sealants Corp.",
                       ("9 Mopar Circle", "Ridgeview, OH 44999"), "555-0133", "160355",
                       {"logistics": ("Tessaline Global Supply Chain BV", "Havenkade 14, 3011 AA Rotterdam")}),
    "ashgrove": Party("ashgrove", "Ashgrove Finishing Tools", "Ashgrove Finishing Tools Company",
                      ("P.O. Box 3302", "Kettering, MA 02999-3302"), "555-0151", "131877",
                      {"group": ("UNIPRO Buying Cooperative", "4100 Cooperative Blvd", "Lakeport, FL 33999")}),
    "fernhollow": Party("fernhollow", "Fernhollow Garden Products", "Fernhollow Garden Products LLC",
                        ("1010 Orchard Turnpike", "St. Elmo, MO 63999"), "555-0164", "142290"),
    "northgate": Party("northgate", "Northgate Abrasives", "NORTHGATE ABRASIVES GmbH & Co.",
                       ("Schleifweg 7", "D-99999 Kornstadt"), "+49 555 0101", "177020"),
}

CARRIERS = {
    "ridgeline": Party("ridgeline", "Ridgeline Freight Lines", "RIDGELINE FREIGHT LINES",
                       ("P.O. BOX 7720", "LYNCHBURG, VA 24599"), "555-0171", extra={"scac": "RDGL"}),
    "oldharbor": Party("oldharbor", "Old Harbor Express", "OLD HARBOR EXPRESS, INC",
                       ("1 Wharf Drive", "Mattapoisett, MA 02799"), "555-0177", extra={"scac": "OHEX"}),
    "granite": Party("granite", "Granite State Freight", "GRANITE STATE FREIGHT",
                     ("P.O. Box 909", "Concordia, PA 15999"), "555-0179", extra={"scac": "GSFT"}),
    "keystone": Party("keystone", "Keystone LTL", "KEYSTONE LTL", ("400 Route 9", "Harrow, PA 17999"),
                      "555-0180", extra={"scac": "KYLT"}),
}

AP_VENDORS = {
    "liftwell": Party("liftwell", "Liftwell Equipment Services", "Liftwell Equipment Services Corp.",
                      ("P.O. Box 6110", "Cincinnatus, OH 45999"), "555-0185"),
    "stoneway": Party("stoneway", "Stoneway Truck Leasing", "STONEWAY TRUCK LEASING",
                      ("P.O. Box 3307", "Elm Prairie, IL 60999"), "555-0188"),
    "bluewater": Party("bluewater", "Bluewater Customs Brokerage", "BLUEWATER CUSTOMS BROKERAGE INC",
                       ("150-22 Rockaway Blvd", "Jamaica Flats, NY 11499"), "555-0192"),
    "cloudledger": Party("cloudledger", "CloudLedger Software", "CloudLedger Software, Inc.",
                         ("500 Market Street, Suite 1200", "San Mateo Bay, CA 94999"), "555-0196"),
}

# ---------------------------------------------------------------------------
# Line items
# ---------------------------------------------------------------------------

CATALOG = {
    "brightline": [
        ("DRYWALL JAB SAW WOOD HANDLE", "EA"), ("SOFT GRIP SCRAPER 1-1/8in", "EA"),
        ("CARBIDE SCRAPER BLADE 2in", "EA"), ("SNAP-OFF BLADES 9MM 5PK", "BOX"),
        ("EASY CUTTER UTILITY KNIFE", "EA"), ("SNAP KNIFE 18MM W/3 BLADES", "EA"),
        ("PUTTY KNIFE SET 3PC", "SET"), ("FLEX WALL SCRAPER 3in NYLON", "EA"),
        ("5-IN-1 PAINTERS TOOL", "EA"), ("EXTENDABLE FLAT SCRAPER", "EA"),
        ("TAPE KNIFE 10in SOFT GRIP", "EA"), ("JOINT KNIFE 4in FLEX", "EA"),
        ("RUBBER SANDING BLOCK", "EA"), ("HARDENED STEEL BRUSH COMB", "EA"),
        ("POURING SPOUT 5 GALLON", "EA"), ("PAINT MIXER HELIX 5 GAL", "EA"),
        ("SPREADER SMOOTHER TOOL", "EA"), ("PAINTERS TRIPODS 12PK", "PK"),
        ("SANDING BARS ANGLED FINE", "EA"), ("STRIPPER BRUSH NYLON 7in", "EA"),
        ("SCRUB BRUSH SOFT GRIP", "EA"), ("NOTCHED TROWEL SQ 1/4in", "EA"),
        ("GROUT FLOAT RUBBER", "EA"), ("CAULK GUN DRIPLESS", "EA"),
        ("WIRE BRUSH 4 ROW", "EA"), ("MASKING FILM 99FT", "RL"),
    ],
    "corvane": [
        ("TILE-SET PREMIUM WHITE THINSET 50LB", "BAG"), ("LATEX MORTAR WHITE 40LB", "BAG"),
        ("MASTIC MULTIPURPOSE 3.5 GAL PAIL", "PL"), ("SELF-LEVELING UNDERLAYMENT 50LB", "BAG"),
        ("GROUT SANDED CHARCOAL 25LB", "BAG"), ("FLOOR PRIMER 1 GAL", "GL"),
        ("CONSTRUCTION ADHESIVE 10OZ", "CS"), ("SEAM SEALER CLEAR 8OZ", "CS"),
    ],
    "tessaline": [
        ("PL MIRROR/GRANITE ADHESIVE 10OZ", "EA"), ("FOAM VOC LATEX BLUE 28OZ", "EA"),
        ("PREMIUM CONSTRUCTION ADH 4OZ", "EA"), ("QUAD MAX SIDING SEALANT 9.5OZ", "EA"),
        ("ADV SILICONE K&B CLEAR 2.8OZ", "EA"), ("ADV SILICONE K&B WHITE 2.8OZ", "EA"),
        ("ADV SILICONE K&B WHITE 10.1OZ", "EA"), ("ACRYLIC CAULK ALMOND 10.1OZ", "EA"),
        ("WINDOW & DOOR SEALANT BRONZE", "EA"),
    ],
    "ashgrove": [
        ("3in PRO STAINLESS 8 IN 1", "EA"), ("8x8 SELF-ADH WALL PATCH", "EA"),
        ("12in MUD PAN STAINLESS", "EA"), ("14in MUD PAN STAINLESS", "EA"),
        ("6in MAXGRIP PRO JAB SAW", "EA"), ("ECONOMY POLE SANDER HEAD", "EA"),
        ("ALUMINUM POLE SANDER HEAD", "EA"), ("DRYWALL HAND SANDER", "EA"),
        ("28in POWER DRIVEN MUD MIXER", "EA"), ("12in MUD PAN PLASTIC", "EA"),
        ("13in MASONRY/DRYWALL HAWK PRO", "EA"), ("DUST-FREE SANDING KIT", "KT"),
        ("6in PRO PROJECT TAPING KNIFE", "EA"), ("10in PRO PROJECT TAPING KNIFE", "EA"),
        ("8in PRO STAINLESS TAPING KNIFE", "EA"), ("5-WAY SMOOTHING TOOL", "EA"),
        ("4x4 SELF ADH WALL PATCH ALUM", "EA"), ("TUBULAR METAL BLD HOLDER", "EA"),
        ("CONTOUR SCRAPER KIT", "KT"), ("1in 2-EDGE SCRAPER", "EA"),
        ("1-1/2in 4-EDGE SCRAPER", "EA"), ("CARBIDE SCRAPER MAXXGRIP PRO", "EA"),
        ("ANGLE PRY BAR/SCRAPER", "EA"), ("GLASS CUTTER", "EA"),
        ("GLAZING POINTS PUSH STYLE", "BX"), ("MINI GUIDE PT/TRIM GUARD", "EA"),
        ("PAINT BRUSH & ROLLER CLEANER", "EA"), ("PAINT CAN OPENERS 2PK", "PK"),
        ("POWER MIXER 2-1/4 IMP", "EA"), ("WIRE BRUSH 6X1 HCS", "EA"),
        ("FLEX PUTTY KNIFE 1-1/4in", "EA"), ("STIFF CHISEL PUTTY KNIFE", "EA"),
        ("FLEX JOINT KNIFE 4in", "EA"), ("SANDING SPONGES IRREGULAR 100PC", "DSP"),
    ],
    "fernhollow": [
        ("WAC MRS PLS MEN 12OS/72 TRI", "EA"), ("WAC VLV MEL 1CH 12OS/48 TRI", "EA"),
        ("WAC MRS PLS M CUP 12OS/72 TRI", "EA"), ("WAC VLV PLS 2CH 12OS/48 TRI", "EA"),
        ("SPR HD CIR WHR 6OS ES", "EA"), ("WAT ACC MNS CAP 2PK BRASS", "PK"),
        ("NZL HD CLE TWT BRS 24OS ES", "EA"), ("NZL MD WAT RTG 7PAT 40OS ES", "EA"),
        ("NZL LD WAT RTG 7PAT 40OS ES", "EA"), ("WAT ACC VLV SOV DUAL BRS", "EA"),
        ("SPR LD CIR SOT 6OS ES", "EA"), ("WAC MRS RBR WSR 12OS/240 ES", "EA"),
        ("NZL PRO CLE TWT 8VDC ES", "EA"), ("HSE SD FLX 100F 5/8 2CA EF", "EA"),
        ("WAC VLV BRS 4CH 6OS TRI", "EA"),
    ],
    "northgate": [
        ("SANDING DISC P80 125MM 50/PK", "PK"), ("SANDING DISC P120 125MM 50/PK", "PK"),
        ("ABRASIVE ROLL P180 115MM x 50M", "RL"), ("FLAP DISC 40 GRIT 115MM", "EA"),
        ("SANDING SPONGE MEDIUM 4-SIDED", "EA"), ("STEEL WOOL #0000 12PK", "PK"),
    ],
}

PRICE_DP = {"brightline": 3, "corvane": 2, "tessaline": 2, "ashgrove": 5, "fernhollow": 2, "northgate": 4}


@dataclass
class Line:
    number: int
    product: str           # buyer's internal product number
    vendor_item: str
    description: str
    uom: str
    ordered: Decimal
    price: Decimal         # vendor unit price
    discount: Decimal | None = None
    shipped: Decimal | None = None
    backordered: Decimal | None = None
    picked: Decimal | None = None
    bin: str = ""
    weight: Decimal | None = None
    lot: str = ""
    upc: str = ""

    def net_price(self):
        if self.discount:
            return (self.price * (Decimal(100) - self.discount) / Decimal(100)).quantize(Decimal("0.0001"))
        return self.price

    def amount(self, qty=None):
        qty = self.ordered if qty is None else qty
        gross = qty * self.price
        if self.discount:
            gross = gross * (Decimal(100) - self.discount) / Decimal(100)
        return money(gross)


def make_lines(vendor_key, count, seed, *, discounts=0, backorders=0, big_qty=False):
    rng = rng_for("lines", vendor_key, seed)
    catalog = CATALOG[vendor_key]
    dp = PRICE_DP[vendor_key]
    lines = []
    for n in range(1, count + 1):
        desc, uom = catalog[(n - 1) % len(catalog)]
        if n > len(catalog):
            desc = f"{desc} {['II', 'XL', 'PRO', 'LG', 'SM', 'BLK'][(n // len(catalog)) % 6]}"
        qty = Decimal(rng.choice([1, 2, 4, 5, 6, 10, 12, 20, 24, 25, 30, 48, 50, 60, 96, 100, 144, 216, 300]))
        if big_qty and rng.random() < 0.3:
            qty = Decimal(rng.choice([560, 756, 1128, 1344, 1488]))
        cents = rng.randint(40, 4200)
        price = (Decimal(cents) / Decimal(100)).quantize(Decimal(1).scaleb(-dp))
        if dp >= 4 and rng.random() < 0.4:
            price = (price + Decimal(rng.randint(1, 99)) / Decimal(10 ** dp)).quantize(Decimal(1).scaleb(-dp))
        vendor_item = {
            "brightline": lambda: rng.choice(["DJS", "FE", "CB", "SNB", "EK", "KS", "DS", "X3", "SG", "FS", "RB", "BC", "GP", "HM", "SST", "PT"]) + str(rng.randint(1, 40)),
            "corvane": lambda: f"{rng.randint(30600000, 30899999)}",
            "tessaline": lambda: f"{rng.randint(1400000, 2899999)}",
            "ashgrove": lambda: f"{rng.randint(1000, 49999):05d}",
            "fernhollow": lambda: f"{rng.randint(800000, 875000)}-{rng.randint(1001, 1022)}",
            "northgate": lambda: f"NG-{rng.randint(100, 999)}.{rng.randint(10, 99)}",
        }[vendor_key]()
        line = Line(
            number=n, product=f"{rng.randint(14000000, 59999999):08d}", vendor_item=vendor_item,
            description=desc, uom=uom, ordered=qty, price=price,
            bin=f"07/{rng.randint(1, 33):02d}/{rng.randint(1, 40):03d}/{rng.choice('ABCDEFG')}{rng.randint(1, 3):02d}",
            weight=(qty * Decimal(rng.randint(5, 400)) / Decimal(100)).quantize(CENT),
            lot=f"UP{rng.randint(26100000, 26499999)}", upc=f"0{rng.randint(10**10, 10**11 - 1)}",
        )
        lines.append(line)
    for line in rng.sample(lines, min(discounts, len(lines))):
        line.discount = Decimal(rng.choice(["5", "10", "15.00", "2.5"]))
    for line in lines:
        line.shipped = line.ordered
        line.backordered = Decimal(0)
        line.picked = line.ordered
    for line in rng.sample(lines, min(backorders, len(lines))):
        short = (line.ordered / 2).to_integral_value()
        line.shipped = line.ordered - short
        line.backordered = short
    return lines


# ---------------------------------------------------------------------------
# Field helpers
# ---------------------------------------------------------------------------

def field_value(value, pages, anchor, reason=None):
    if value is None or value == []:
        return {"value": None, "pages": [], "anchor": None, "confidence": None,
                "unavailable_reason": reason or "not printed on the document"}
    return {"value": value, "pages": sorted(set(pages)), "anchor": anchor,
            "confidence": None, "unavailable_reason": None}


def fmt_date(d: date, style: str):
    months = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    long = ["January", "February", "March", "April", "May", "June", "July", "August",
            "September", "October", "November", "December"]
    return {
        "mdy": f"{d.month}/{d.day}/{d.year}",
        "mmddyyyy": f"{d.month:02d}/{d.day:02d}/{d.year}",
        "mmddyy": f"{d.month:02d}/{d.day:02d}/{d.year % 100:02d}",
        "mdyy": f"{d.month}/{d.day}/{d.year % 100:02d}",
        "ddmonyy": f"{d.day:02d}{months[d.month - 1]}{d.year % 100:02d}",
        "mon-dd-yyyy": f"{months[d.month - 1]}-{d.day:02d}-{d.year}",
        "dd.mm.yyyy": f"{d.day:02d}.{d.month:02d}.{d.year}",
        "iso": d.isoformat(),
        "long": f"{long[d.month - 1]} {d.day}, {d.year}",
        "dd-mon-yy": f"{d.day:02d}-{months[d.month - 1].title()}-{d.year % 100:02d}",
    }[style]


def fmt_amount(value: Decimal, style="us", dp=2):
    q = Decimal(value).quantize(Decimal(1).scaleb(-dp))
    neg = q < 0
    text = f"{abs(q):,.{dp}f}"
    if style == "eu":
        text = text.replace(",", "_").replace(".", ",").replace("_", ".")
    elif style == "plain":
        text = text.replace(",", "")
    if neg:
        return {"paren": f"({text})", "trailing": f"{text}-"}.get(style_neg(style), f"-{text}")
    return text


def style_neg(style):
    return {"us-paren": "paren", "us-trailing": "trailing"}.get(style, "minus")


def qty_text(value: Decimal, dp=0):
    if value is None:
        return ""
    return f"{value:.{dp}f}" if dp else f"{int(value):,}" if value == value.to_integral_value() else str(value)
