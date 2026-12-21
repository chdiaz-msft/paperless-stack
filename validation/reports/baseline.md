# Validation corpus baseline

Corpus: 87 sources, 242 documents (generator 1.0.0). Offline OCR available: True. Runtime 23s.

Headers and rows are extracted on each document's *true* pages, so they measure extraction independently of separation. A low baseline is expected: the lab parser targets the two toy layouts in phase1/fixtures, not the layouts in this corpus.

### Overall

| Metric | Correct | Total | Rate |
|---|---:|---:|---:|
| doc_type | 123 | 238 | 52% |
| headers | 0 | 1037 | 0% |
| intake | 83 | 83 | 100% |
| row_cells | 0 | 14191 | 0% |
| row_count | 0 | 111 | 0% |
| separation | 193 | 238 | 81% |

### Headers by field

| Metric | Correct | Total | Rate |
|---|---:|---:|---:|
| header:AGREEMENT_NO | 0 | 5 | 0% |
| header:AMOUNT_DUE | 0 | 24 | 0% |
| header:BOL_NUMBER | 0 | 33 | 0% |
| header:DOC_DATE | 0 | 237 | 0% |
| header:DOC_ID | 0 | 98 | 0% |
| header:DOC_NATURE | 0 | 24 | 0% |
| header:DUTIES_ACH_AMOUNT | 0 | 4 | 0% |
| header:ENTRY_NO | 0 | 4 | 0% |
| header:PO_NUMBER | 0 | 214 | 0% |
| header:SHIPMENT_NO | 0 | 48 | 0% |
| header:TOTAL_AMOUNT | 0 | 111 | 0% |
| header:VENDOR_NAME | 0 | 235 | 0% |

### By document type

| Metric | Correct | Total | Rate |
|---|---:|---:|---:|
| Bill of Lading:doc_type | 33 | 33 | 100% |
| Bill of Lading:headers | 0 | 132 | 0% |
| Freight Bill:doc_type | 0 | 7 | 0% |
| Freight Bill:headers | 0 | 35 | 0% |
| Freight Invoice:doc_type | 0 | 4 | 0% |
| Freight Invoice:headers | 0 | 23 | 0% |
| Invoice:doc_type | 60 | 87 | 69% |
| Invoice:headers | 0 | 448 | 0% |
| Overstock Sheet:doc_type | 3 | 3 | 100% |
| Overstock Sheet:headers | 0 | 8 | 0% |
| Packing List:doc_type | 22 | 48 | 46% |
| Packing List:headers | 0 | 192 | 0% |
| Pick List:doc_type | 0 | 13 | 0% |
| Pick List:headers | 0 | 38 | 0% |
| Purchase Order:doc_type | 0 | 37 | 0% |
| Purchase Order:headers | 0 | 148 | 0% |
| unknown:doc_type | 5 | 6 | 83% |
| unknown:headers | 0 | 13 | 0% |

### By layout

| Metric | Correct | Total | Rate |
|---|---:|---:|---:|
| bol_branded:doc_type | 4 | 4 | 100% |
| bol_branded:headers | 0 | 16 | 0% |
| bol_vics:doc_type | 29 | 29 | 100% |
| bol_vics:headers | 0 | 116 | 0% |
| buyer_overstock:doc_type | 3 | 3 | 100% |
| buyer_overstock:headers | 0 | 8 | 0% |
| buyer_pick:doc_type | 0 | 13 | 0% |
| buyer_pick:headers | 0 | 38 | 0% |
| buyer_po:doc_type | 0 | 37 | 0% |
| buyer_po:headers | 0 | 148 | 0% |
| buyer_po:row_cells | 0 | 37 | 0% |
| buyer_po:row_count | 0 | 37 | 0% |
| cert_analysis:doc_type | 1 | 1 | 100% |
| cert_analysis:headers | 0 | 3 | 0% |
| customs_invoice:doc_type | 4 | 4 | 100% |
| customs_invoice:headers | 0 | 28 | 0% |
| delivery_receipt:doc_type | 3 | 3 | 100% |
| delivery_receipt:headers | 0 | 6 | 0% |
| equipment_invoice:doc_type | 0 | 4 | 0% |
| equipment_invoice:headers | 0 | 24 | 0% |
| fax_cover:doc_type | 1 | 1 | 100% |
| fax_cover:headers | 0 | 2 | 0% |
| freight_bill:doc_type | 0 | 7 | 0% |
| freight_bill:headers | 0 | 35 | 0% |
| freight_invoice:doc_type | 0 | 4 | 0% |
| freight_invoice:headers | 0 | 23 | 0% |
| inv_classic:doc_type | 27 | 28 | 96% |
| inv_classic:headers | 0 | 140 | 0% |
| inv_classic:row_cells | 0 | 28 | 0% |
| inv_classic:row_count | 0 | 28 | 0% |
| inv_edi:doc_type | 8 | 8 | 100% |
| inv_edi:headers | 0 | 40 | 0% |
| inv_edi:row_cells | 0 | 8 | 0% |
| inv_edi:row_count | 0 | 8 | 0% |
| inv_grid:doc_type | 5 | 7 | 71% |
| inv_grid:headers | 0 | 35 | 0% |
| inv_grid:row_cells | 0 | 7 | 0% |
| inv_grid:row_count | 0 | 7 | 0% |
| inv_material:doc_type | 11 | 11 | 100% |
| inv_material:headers | 0 | 55 | 0% |
| inv_material:row_cells | 0 | 11 | 0% |
| inv_material:row_count | 0 | 11 | 0% |
| inv_modern:doc_type | 0 | 9 | 0% |
| inv_modern:headers | 0 | 45 | 0% |
| inv_modern:row_cells | 0 | 9 | 0% |
| inv_modern:row_count | 0 | 9 | 0% |
| inv_sales:doc_type | 0 | 11 | 0% |
| inv_sales:headers | 0 | 55 | 0% |
| inv_sales:row_cells | 0 | 11 | 0% |
| inv_sales:row_count | 0 | 11 | 0% |
| pack_dotmatrix:doc_type | 0 | 7 | 0% |
| pack_dotmatrix:headers | 0 | 28 | 0% |
| pack_landscape:doc_type | 5 | 8 | 62% |
| pack_landscape:headers | 0 | 32 | 0% |
| pack_lots:doc_type | 11 | 11 | 100% |
| pack_lots:headers | 0 | 44 | 0% |
| pack_slip:doc_type | 6 | 6 | 100% |
| pack_slip:headers | 0 | 24 | 0% |
| pack_summary:doc_type | 0 | 16 | 0% |
| pack_summary:headers | 0 | 64 | 0% |
| software_invoice:doc_type | 1 | 1 | 100% |
| software_invoice:headers | 0 | 6 | 0% |
| vehicle_lease_invoice:doc_type | 4 | 4 | 100% |
| vehicle_lease_invoice:headers | 0 | 20 | 0% |
| vendor_statement:doc_type | 0 | 1 | 0% |
| vendor_statement:headers | 0 | 2 | 0% |

### By page rendering

| Metric | Correct | Total | Rate |
|---|---:|---:|---:|
| mixed:doc_type | 1 | 1 | 100% |
| mixed:headers | 0 | 4 | 0% |
| mixed:separation | 0 | 1 | 0% |
| raster:doc_type | 52 | 113 | 46% |
| raster:headers | 0 | 495 | 0% |
| raster:separation | 78 | 113 | 69% |
| vector:doc_type | 70 | 124 | 56% |
| vector:headers | 0 | 538 | 0% |
| vector:separation | 115 | 124 | 93% |
