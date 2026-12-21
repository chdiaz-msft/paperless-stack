# Synthetic validation corpus

A checked-in validation set of **87 source files, 621 pages, 242 logical documents and 2,064 ground-truth
line items**. Each file has page-level and field-level truth in `corpus/manifest.json`. A deterministic
generator produces the set, and a scorer runs the lab's own extraction pipeline against it.

The layouts, failure modes and quirks were studied from the real purchasing paperwork set (buyer POs and
pick lists, vendor invoices, packing lists and BOLs, carrier delivery receipts and a mixed AP scan batch).
**Every name, address, identifier and amount is fictional.** The buyer is *Harbor Point Coatings Supply
(HPCS)*, and vendors and carriers are invented. No real document, logo or value was copied, so the corpus is
safe for this public repository. Like `phase1/fixtures`, it is synthetic and unreviewed: passing validation
is not owner approval.

```powershell
python validation\build_corpus.py          # regenerate corpus\ and manifest.json (~100 s)
python validation\validate_corpus.py       # schema + semantic checks against the files
python -m unittest discover -s validation\tests
app\.venv\Scripts\python validation\evaluate.py --out validation\reports\baseline   # score the lab pipeline
python validation\build_corpus.py --oversize   # optional >25 MiB file in corpus-local\ (git-ignored)
```

Requirements: `validation/requirements.txt` (PyMuPDF 1.24, Pillow, numpy, jsonschema). Run `evaluate.py` with
the app's virtualenv so it uses the app's PyMuPDF 1.28 and its optional Windows OCR.

## What is in it

| Folder | Files | Pages | Docs | What it exercises |
|---|---:|---:|---:|---|
| `packets/` | 29 | 62 | 30 | Six vendor packets (PO, invoice, packing list, BOL, pick lists, delivery receipt), one file per document, scanned the way receiving scans them |
| `batches/` | 7 | 469 | 137 | Whole packet in one scan; shuffled + duplex + upside-down; patch-code separator sheets; mixed native/scanned pages; 30-page mixed AP batch; exactly 200 pages (limit) and 201 pages (rejected) |
| `ap/` | 2 | 2 | 2 | Software subscription invoice (native), standalone freight bill that also appears inside the AP batch |
| `quality/` | 19 | 20 | 19 | One invoice captured 19 ways: native, 300/200/150/100 dpi, gray JPEG, colour, 3° and -7° skew, upside down, sideways, faded, speckle, blur, fax, stain + punch holes + show-through, clean and noisy hidden OCR layers, no handwriting, `/Rotate 90` |
| `formats/` | 6 | 10 | 8 | PNG, phone-photo JPEG, multi-page Group 4 TIFF, grayscale LZW TIFF, US Legal pages, Letter-landscape + A4 + Tabloid in one PDF |
| `identifiers/` | 5 | 30 | 28 | Near-miss POs (`260012-00` vs `-01`, `026001-20`, `004417-00`…), two shipments + backorder release `-01`, date/amount format zoo, twelve PO label variants beside distractors, one invoice for three POs |
| `rows/` | 4 | 7 | 4 | 120-row invoice with repeated headers, line discounts, backorders and a freight charge; 1-row invoice; 4-dp prices and fractional quantities; 1-line PO |
| `exceptions/` | 7 | 17 | 11 | Overstock sheets (typed / handwritten / blank PO), pages out of order + duplicate feed, continuation pages only, unknown types (statement, certificate of analysis, fax cover), credit note, invoice that does not foot |
| `intake/` | 6 | 2 | 1 | Password-encrypted, owner-restricted, truncated (repaired, blank page), zero bytes, HTML named `.pdf`, broken xref (repaired, accepted) |
| `duplicates/` | 2 | 2 | 2 | Rescan of an annotated pick list; the same pick list before anyone wrote on it |

**Types:**

- **PO/receiving:** Purchase Order 37, Invoice 74, Packing List 50 (including the "Packing Slip" alias), Bill of Lading 34, Pick List 13, Overstock Sheet 3, plus 7 deliberately unknown documents (carrier delivery receipts, vendor statement, certificate of analysis, fax cover).
- **AP:** Freight Bill 7, Freight Invoice 4, and Invoice 13 across all four natures: equipment maintenance, vehicle lease, customs brokerage and software subscription.

**Real-world quirks reproduced (all with fictional values):**

- **Sideways buyer POs:** landscape POs scanned sideways onto portrait sheets, with circled received quantities and a RECEIVED stamp.
- **Hand-marked pick lists:** monospace pick lists whose only date is handwritten, with picker names and struck-through quantity overrides.
- **Missing terms page:** an invoice printed "Page 1 / 3" whose terms page was never scanned.
- **Label distractors:**
  - "Purchase Order Number" beside "Order Number" and "Shipping Ref No".
  - "Payable To" names a buying group, not the vendor.
  - Two `Date :` lines on an EDI browser printout.
- **PO format defects:** a vendor that transposes the PO digits on its own paperwork, and carrier receipts that print the PO without its hyphen.
- **Identifier and amount traps:** a BOL number that looks like a date, a BOL number with eleven leading zeros, and amounts printed without trailing zeros.
- **AP batch layouts:** two freight bills on one sheet, freight invoices whose PO is "IN BODY", vehicle-lease continuation pages that carry no vendor name, "intentionally left blank" sheets, and customs duties paid by ACH that must stay out of the amount due.

## Manifest (schema version 2)

`manifest.schema.json` extends `phase1/manifest.schema.json` (version 1) with:

- **`sources[]`:** `format`, `bytes`, `scenario`, `tags`, and `expected_intake` (`accept`/`reject` plus the exact message `analyze()` raises).
- **`page_dispositions[]`:** each page carries:
  - `disposition`: `document`, `shared`, `blank`, `separator`, `duplicate` or `unreadable`.
  - `render`: `vector`, `raster` or `photo`.
  - `text_layer`: `native`, `none`, `ocr-clean` or `ocr-noisy`.
  - Geometry: content rotation, `/Rotate`, skew, dpi and colour.
  - Capture: scan effects and handwriting/stamp annotations.
- **`documents[]`:**
  - `collection`: `po-receiving` or `ap`.
  - `doc_type`: the six canonical types, plus Freight Bill and Freight Invoice for AP, or `null`.
  - `doc_nature`, `printed_title` and `layout`.
  - `headers`: the MVP fields from the DMS field list, with page and anchor-label evidence.
  - `phase2`: nice-to-have fields with evidence.
  - `rows`: the same 18-cell contract as phase 1.
  - `po_links`: the *true* PO links, which can differ from the printed PO.
  - `issues` and `tags`.
- **`coverage`:** an index from every tag, issue, type, layout, disposition, effect and annotation kind to the sources that exercise it.
- **`stats`:** corpus totals.

Header values are what the document *says*, normalised: ISO dates, plain decimals, PO numbers as a list.
When the document prints something wrong, the header carries the printed value, `po_links` carries the
truth, and an issue explains the difference. Values that come only from handwriting use the anchor
`handwritten`. They exist only on scans that actually draw them; on the un-annotated version of the same
form they become unavailable with an issue. `received_quantity` is never inferred from circles or ticks.

Issue vocabulary used beyond phase 1:

- **Paging:** `missing_pages`, `page_out_of_order`, `duplicate_page`.
- **PO problems:** `po_mismatch_with_packet`, `po_format_nonstandard`, `placeholder_po_resolved_from_body`.
- **Handwriting:** `handwritten_quantity_change`.
- **Document class:** `credit_note`.
- **Missing values:** `missing_required_vendor`, `missing_required_doc_id`, `missing_required_total`.

## How truth stays honest

Layouts record evidence *while they draw*: the anchor label, the page and the exact printed value. Ground
truth therefore cannot drift from the pages. `validate_corpus.py` then checks the result against the files:

- **File integrity:** hashes and real page/frame counts.
- **Intake:** the expected outcome, mirroring `analyze()`.
- **Page accounting:** page dispositions cover every page once, and document pages agree with dispositions (shared pages need two documents).
- **Headers:** required header sets per collection/type/nature, and the evidence and unavailable-reason rules.
- **Value formats:** the `######-##` PO format unless flagged, and ISO dates.
- **Self-organization:** never captured as the vendor.
- **Arithmetic:** every line amount equals quantity × price × discount; invoice subtotals and totals foot unless `arithmetic_discrepancy` is set; PO subtotals derive from the printed 4-dp cost.

The tests also regenerate six sources and compare their bytes with the checked-in files (skipped when the
handwriting font differs).

Generation is deterministic: seeded per source, with fixed metadata and no random IDs. Byte-identical
output needs the same library versions and fonts. Handwriting uses Ink Free and stamps use Arial Bold on
Windows, with fallbacks elsewhere. Encrypted files are never byte-stable.

## Baseline (`reports/baseline.md`)

Scored against the current lab pipeline (PyMuPDF 1.28.2 with Windows OCR):

| Metric | Result |
|---|---|
| Intake decisions | 83/83 |
| Proposed groups that exactly equal a true document | 193/238 (81%, mostly single-page documents that fall out as singletons) |
| Document type | 123/238 (52%) |
| Header values | 0/1,037 |
| Line-item cells | 0/14,191 |

A low score is expected: the parser targets the two toy `KEY: value` layouts in `phase1/fixtures`, and
this corpus is the yardstick for replacing it. Findings so far:

- **Labels:** `_labels()` recognises only literal field keys (`PO_NUMBER:`) and `Customer PO`. None of the
  eleven real PO labels in this corpus (`P.O. Number`, `Purchase Order Number`, `Member PO #`,
  `Purchaser's Ref`, `Cust. PO Number`, `CUSTOMER ORDER NUMBER`…) is matched.
- **Sideways scans:** OCR is rotated only for landscape-*shaped* pages. Landscape content scanned onto a
  portrait sheet (every buyer PO and two packing lists) is read as noise.
- **Titles:** they must equal a whole line. `Sales Invoice`, `PACKING LIST BY ITEM`, `Order Packing List` and
  `RECHNUNG / INVOICE` are not typed, and no AP type exists.

To compare a change, run `evaluate.py --out <path>` before and after and diff the two Markdown reports.
The JSON beside each report holds every predicted group, type, header value and extractor issue per
document.

## Not covered

- Real handwriting: the corpus uses a handwriting font plus procedural circles, ticks and signatures.
- Real scanner optics or real OCR errors beyond the simulated effects and the noisy hidden-text variant.
- Any owner or controller review.
- Files over 25 MiB are generated on demand only (`--oversize`) to keep the repository small.
