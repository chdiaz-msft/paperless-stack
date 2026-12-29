# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Primary: document-review operator.** A back-office clerk (AP / receiving) who turns stacks of scanned purchasing paperwork into trustworthy, searchable records. Their job: upload mixed PDF batches, confirm how pages split into documents, check extracted headers and line items against the original page, correct what is wrong, approve, and later find every document tied to a PO.
- **Decision-maker: controller / finance lead.** Watches the walkthrough and decides whether the approach is worth adopting. Judges it on whether the data can be trusted and whether the paperwork for a PO can be found quickly, not on the technology.
- **Access roles in the lab:** operator (edit, approve), viewer (read-only), restricted (sees nothing). A separate repository-linked operator identity exists for the Paperless-backed library.

## Product Purpose

The Document lab is an isolated proof-of-concept workspace on top of Paperless-ngx. It takes mixed scanned batches and turns them into typed, reviewed documents with structured PO and invoice line items, linked to one or more PO numbers, and searchable by exact identifier.

Success means a controller watching the walkthrough believes three things: extracted values can be checked against the source without hunting, nothing becomes an indexed fact without a person approving it, and all the paperwork for a PO comes back from one exact search.

**Horizon: demo and evaluation only.** It proves feasibility. A production build, if any, would come later and may be separate. Production role mapping, migration, deployment and performance targets are explicitly out of scope.

## Positioning

Plain Paperless stores documents and metadata, and Paperless-AI/GPT suggest metadata, but none of them gives the operator:

1. **One workspace** with the original PDF page beside editable headers and line items, where every value points back to its source page.
2. **Human approval before indexing.** A machine suggestion is a proposal, not a fact, until a reviewer approves it.
3. **Exact, many-to-many PO retrieval.** One BOL can belong to several POs, and an exact search (`000123-A`) is kept separate from a partial "contains" search.

## Operating Context

- Desktop browser, local only (`http://127.0.0.1:58080/`), Django development server; never exposed externally.
- Main areas: **Library** (search and filters, JSON/CSV export), **Review queue** (documents in Needs review), **Batches** (intake of up to 25 PDFs, 25 MiB and 200 pages each, with per-source processing state and retry), and **Review** (PDF viewer with page, zoom and rotate controls; page groups; headers; line-item grid; split, merge and reorder; approval).
- Background worker and repository sync run alongside; state is visible as processing state and "Repository sync" status, and the page is refreshed by hand to see progress.
- Used live in a roughly 15-minute presenter-led walkthrough for a controller (see `Demo-Script.md`), and in automated Edge browser tests (`app/browser.cjs`).

## Capabilities and Constraints

- **Six canonical document types:** Purchase Order, Invoice, Packing List, Bill of Lading, Pick List, Overstock Sheet. "Packing Slip" is an input alias, not a seventh type. Unknown documents stay in review without an invented type.
- **Required headers:** `PO_NUMBER`, `DOC_TYPE`, `VENDOR_NAME`, `DOC_DATE` on every type, plus per-type fields (e.g. `TOTAL_AMOUNT`, `DOC_ID`, `SHIPMENT_NO`, `BOL_NUMBER`). A missing required value creates a review issue.
- **Structured rows** for POs and invoices only: line number, product and vendor item numbers, description, the different quantities, UOM, unit price, discount, line amount, bin, weight. Decimal arithmetic, so values like `1.2345` are kept exactly. Identifiers stay as text, so leading zeros survive.
- **States and terms used in the UI:** Needs review, approved, Read only, Repository sync state, revision, source pages, page groups, ambiguous boundary, issues, blockers, proposal vs. indexed fact.
- **Accounts payable:** Open an indexed invoice and choose **Compare with purchase order** for reviewed line differences and earlier visible billings.
  Use **Repeat bills** to compare possible duplicate invoices without removing either original, and **AP exceptions** to assign follow-up, record disputed amounts and track resolution.
- **Explicitly excluded:** payment or business approvals, GL coding, ERP posting, automatic three-way matching, automatic reviewer assignment, receiving, and freight-invoice workflows.
- **Data:** synthetic PDFs only (Supplier A and B layouts). The parser targets those two layouts, not arbitrary vendor forms.
- **Stack in place:** Django 5.2 templates, plain CSS (`app/documents/static/`), vanilla JS for the review screen, Playwright/Edge browser tests. No front-end framework.

## Evidence on Hand

- Synthetic fixture library: 22 documents across both suppliers and all six types (`phase1/fixtures/manifest.json`), with recorded walkthrough figures (e.g. `000123-A` returns 9 exact matches; `00012` returns 0 exact and 12 partial).
- Acceptance results and their limits in `Documentation.md` (Synthetic acceptance boundary).
- No real client documents, testimonials, metrics or approvals may be shown or invented. Synthetic expectations are authored by the team, not independently approved.

## Product Principles

1. **The original is the authority.** Every extracted value must be easy to check against its source page; the PDF is never hidden while data is being edited.
2. **Proposals are not facts.** Machine output stays visibly provisional until a person approves it; the UI must never blur that line.
3. **Exact before fuzzy.** Identifiers are matched exactly by default; partial matching is an explicit, labeled choice.
4. **Say what is blocked and why.** Issues, blockers and permission limits are stated plainly, with the next action.
5. **Honest about scope.** It is a synthetic, local evaluation lab and says so; it never implies production readiness or client approval.

## Accessibility & Inclusion

No formal standard has been set. The existing UI already uses landmarks, `aria-label`s, `role="alert"`/`status` live regions and keyboard-focusable regions; future work should keep that baseline (WCAG 2.2 AA is a sensible default, but it has not been agreed).
