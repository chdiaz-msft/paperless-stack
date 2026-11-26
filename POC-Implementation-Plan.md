# Document-processing POC implementation plan

## Outcome and evidence

Complete the journey from batch upload through document separation, extraction, correction, and exact PO retrieval, with the original PDF and editable structured data visible together.
The existing controller walkthrough is an early milestone, not the completed POC.

This generic plan is based on repository configuration and prompts, the [demo script](Demo-Script.md), and the [recorded verification](Documentation.md#demo-verification-2026-11-16).
Historical application results are not a fresh verification of the deployed environment.
No application changes, document changes, or live processing were performed to prepare this plan.

The published scope below retains the existing plan's technical requirements without client-specific evidence.
Private business-context, field-specification, and E2E-demo documents are not distributed or required to run the generic stack.
Authorized PDFs, independently reviewed expected values, and owner decisions remain required for acceptance; no client-verified fixture dataset is published.
Structured PO/invoice rows are required in this POC.
Automated reconciliation remains later.

## 1. What remains

| Capability | Existing baseline | Required implementation |
| --- | --- | --- |
| Document library | Upload, originals, OCR, metadata, full-text search | Preserve source-batch lineage and track every processing outcome |
| Required headers | Only PO Number is recorded as a configured extracted custom field | Type-specific schemas, typed persistence, provenance, normalization, validation, editing, search |
| Classification | Suggestions use the available repository types | Exactly six canonical types; unknown/review state; type-correction reruns |
| PO/invoice items | OCR/table text and a temporary invoice summary | Structured child records, extraction, editable grid, validation, history, export |
| Mixed scans | Multiple files can be uploaded; combined documents remain combined | Automatic semantic separation, continuation handling, grouping review, reversible corrections |
| PO relationships | Text retrieval and one PO custom field | Many-to-many links, exact identifier search, related-document navigation |
| Review | Manual queue tag, suggestion Apply, notes | Explicit issues, completeness gates, correction history, protected reviewed values |
| Recovery | Repository task handling and duplicate rejection | Durable batch/job state, idempotent retries, cross-service recovery, duplicate-upload audit |
| User experience | Library and assistant in separate tabs | One review/search workspace, with the PDF visible while editing |

Two current prompt rules need deliberate replacement during integration.
`paperless-gpt\prompts\custom_field_prompt.tmpl` correctly omits a single PO field when multiple POs occur, but that cannot create the required multiple relationships.
`paperless-gpt\prompts\document_type_prompt.tmpl` still maps Packing List to Packing Slip and pick activity to Pick List / Receiving Document, rather than the required canonical names.
Do not simply remove these safeguards before the replacement storage and review path exist.

## 2. Scope and required data

### Headers

Every type requires `PO_NUMBER`, `DOC_TYPE`, `VENDOR_NAME`, and `DOC_DATE`.
PO references must support zero, one, or multiple values in storage; an unavailable required reference creates a review issue.
Document date is not upload date, and the deploying organization's own identities must never become the vendor.

| Canonical type | Additional required headers | Structured rows in this POC |
| --- | --- | --- |
| Purchase Order | `TOTAL_AMOUNT` | Required |
| Invoice | `DOC_ID` (invoice number), `TOTAL_AMOUNT` | Required |
| Packing List | `SHIPMENT_NO` | Later |
| Bill of Lading | `BOL_NUMBER` | Later |
| Pick List | None | Later |
| Overstock Sheet | None | Later |

Treat Packing Slip as an input alias for Packing List, not a seventh type.
Unknown or unsupported documents remain stored in review without inventing a classification.
Map the canonical vendor and type to Paperless correspondent and document type through explicit mappings.
Store the source date separately from repository creation/upload metadata even if a reviewed date is mirrored into Paperless's date field.

### Rows

Support line number, internal product number, vendor item number, description, ordered/picked/shipped/backordered/invoiced quantities, UOM, unit price, discount, line amount, bin location, and line weight.
Extract only values actually supported by each PO or invoice; optional cells remain null rather than blocking on absent Phase 2 detail.
Preserve row order, source pages, confidence availability, and field-level evidence.
Reserve a distinct received-quantity concept for future confirmed receiving evidence.
Do not infer received quantities from circles or ordered quantities on pick lists.

Use decimal arithmetic for amounts, prices, and quantities.
Permit fractional quantities and prices with more than two decimal places.
Keep discount percentages distinct from discount amounts and retain currency context without assuming USD from an unlabeled number.
Header charges, taxes, freight, and rounding may explain row-to-total differences; never fabricate adjustment rows to force agreement.

### Boundaries

Exclude Receiver, freight/service/expense invoice workflows, payment or business approvals, GL coding, ERP posting, automatic reviewer assignment, and automated three-way matching.
Do not expand extraction to all Phase 2 headers merely because the data model can support them.
Ingestion-quality review, basic access control, auditability, recovery, and export are part of this POC, not production-only extras.

## 3. Recommended architecture

Keep Paperless-ngx as the repository and OCR provider.
Add one document-processing application codebase with a web/API process and a background-worker process, integrated through the supported Paperless API rather than a platform fork.
Use PostgreSQL for structured records and durable jobs, with a separate application database and credentials rather than modifying Paperless-owned tables.
Reuse the existing PostgreSQL service if operationally suitable.

| Component | Responsibility and ownership |
| --- | --- |
| Paperless | Logical-document PDFs, OCR content, previews, repository access controls, projected metadata |
| Application API/UI | Upload, progress, review, exact search, related documents, history, export |
| Application worker | Page analysis, separation, classification, extraction, validation, repository synchronization |
| Application database | Authoritative reviewed fields, rows, PO links, grouping versions, issues, runs, jobs, audit |
| Source storage | Immutable uploaded PDFs and hashes, separate from derived logical-document PDFs |
| Configured model endpoint | Schema-constrained extraction/classification suggestions, never direct authority to publish |

The existing Foundry configuration is a starting point, not proof of extraction quality.
At implementation kickoff, validate authorized access to its text and vision capabilities without displaying credentials.
Record model deployment, prompt, schema, and extractor versions for every run.
Continue using embedded text or existing OCR when adequate; use orientation handling and vision selectively without replacing better text blindly.

Paperless custom fields are a searchable display projection, not the canonical row or multi-PO store.
Define one writer for each projected field and processing status.
Keep Paperless-AI automatic processing disabled and prevent Paperless-GPT automatic jobs from competing with application-owned extraction.
Retain the assistants for explicitly manual experiments outside that ownership boundary.

Provide a visible synchronization state when the application has saved a correction but its Paperless projection is pending or failed.
A successful local save must not falsely imply both systems were updated.
Use a transactional outbox and retryable synchronization jobs rather than attempting an unreliable cross-service transaction.

### Minimum records and invariants

| Record | Essential contents and constraints |
| --- | --- |
| Batch / upload event | Actor, time, source references, progress, duplicate-upload outcome |
| Source object | Immutable bytes, content hash, original filename, page count, storage reference |
| Logical document / grouping revision | Stable ID, source, ordered page mapping, active revision, Paperless ID, type, state |
| Extraction run | Input/grouping hash, schema/model/prompt versions, raw response, outcome, timestamps |
| Field value | Raw and normalized candidates, evidence, confidence or unavailable, reviewed current value and origin |
| Vendor / alias | Canonical identity, approved aliases, explicit exclusion of the deploying organization's identities |
| PO reference / document link | Text identifier, normalized key, document ID, provenance, provisional/reviewed state; unique active document/key pair |
| Line / line value | Stable row ID, document and run, source order/pages, typed cells, evidence, reviewer overrides |
| Review issue | Target document/field/row/grouping, reason, blocking state, resolution and actor |
| Job / outbox entry | Stable operation key, stage, attempts, lease, error, next retry, repository task ID |
| Audit event | Actor/service, time, action, before/after, run and document references |

Do not make `(PO_NUMBER, DOC_TYPE)` or vendor invoice number the unique document identity.
Preserve differing scans and annotations even when business identifiers match.
Keep extraction snapshots immutable and human corrections separate so reruns cannot overwrite reviewed data.
Use document revisions for optimistic concurrency; conflicting edits require resolution rather than last-write-wins.
Avoid speculative row matching across reruns: ambiguous row correspondence requires an explicit reviewer comparison.

## 4. Ingestion, separation, and processing

Use this pipeline:

`Preserve source -> analyze pages -> propose logical groups -> resolve uncertain grouping -> classify -> extract -> validate -> review/index -> synchronize`

Repository ingestion of approved groups and structured extraction can run concurrently once grouping is stable.
Page OCR may run before grouping to supply boundary evidence.
Track repository task completion separately from extraction completion.

### Intake and grouping

Accept individual, multipage, and batch PDFs through the application entry point.
Preserve each source before queuing work and show both source-file and resulting logical-document counts.
Define file/page limits and handle malformed, encrypted, unreadable, blank, and rotated pages with explicit outcomes.
Every source page must have an accountable disposition; no page may disappear or be silently duplicated into unrelated documents.

Detect boundaries using content, document headings, printed identifiers, page numbering, and continuation cues.
Do not split every page, every repeated header, or every changed identifier.
Keep continuation and terms pages with their parent, inheriting headers only within a confirmed group.
A single BOL with two POs remains one document, not two documents.

Provide page thumbnails with split, merge, reorder, and boundary correction.
Record the original and revised mappings and regenerate derived PDFs without altering the source.
Changing grouping invalidates affected extraction, PO links, and projections; supersede old logical revisions visibly rather than leaving stale results active.
Do not merge unrelated uploads automatically based only on shared PO or vendor.

### States and publication

Expose Received, Processing, Needs review, Indexed, and Failed, with stage-level detail and a separate synchronization indicator.
Only one current business-processing state applies to a logical document.
A batch may contain successful, review-required, and failed documents at the same time.

Create specific review issues for uncertain grouping/type, missing or conflicting required fields, handwriting, invalid identifiers, uncertain rows, and arithmetic discrepancies.
Treat `IN BODY` and similar placeholders as missing, not searchable identifiers.
Unknown confidence must display as unavailable rather than a fabricated percentage.
Model self-reported certainty is not calibrated accuracy; choose thresholds using measured fixture results.

Publishing as Indexed requires resolved blocking issues, reviewed required values, and acceptable PO/invoice row completeness.
Saving a note or consuming `paperless-gpt-manual` does not satisfy this gate.
Documents with permanently unavailable required information stay in review unless the owner explicitly defines an auditable exception policy.
Review completion means indexing quality, never authorization to pay.

### Recovery and duplicate handling

Use stable keys for each source/grouping/stage and reconcile Paperless task outcomes before resubmitting after a timeout.
Lease jobs so worker crashes can be recovered, bound retries, and expose terminal failures with a deliberate retry action.
Retrying must not duplicate documents, active rows, PO links, or audit claims of successful processing.
If source preservation fails, fail intake explicitly rather than acknowledging a stored upload.

Record an exact-byte reupload as a new upload event referencing the existing source object, subject to access permissions.
Preserve independently annotated scans as distinct sources.
Paperless duplicate rejection alone is insufficient because it does not supply the required application upload history.
Reconcile existing/trash repository documents explicitly instead of deleting and reimporting them to bypass duplicate detection.

## 5. Extraction and the review workspace

Build versioned, type-specific response schemas with shared evidence metadata and nullable unavailable values.
Validate output against the schema before persistence or projection.
Use content and label anchors, not filenames, saved titles, or the largest number on a page.
Keep PO, invoice, supplier order, delivery, shipment, and BOL identifiers separate.

For multi-page tables, distinguish repeated column headers, continuation rows, subtotals, and independent transactions.
Detect truncated model output and incomplete page coverage; fail or flag the affected run rather than accepting a partial table.
Keep printed line numbers separate from internal row IDs.
Allow adding, deleting, correcting, splitting, and merging rows while retaining audit history and source order.

Build the document workspace around an authenticated PDF pane and editable content pane.
Include page navigation, zoom, rotation, OCR text selection where available, type, required fields, row grid, issues, PO links, and related documents.
Clicking a field or row opens its evidence page and highlights coordinates only when reliable coordinates exist.
Provide page references when precise highlighting is unavailable.

Type changes must rerun the correct schema, archive incompatible candidates, and revalidate current fields and rows.
Present proposed rerun changes as a comparison; require explicit acceptance before replacing reviewed values.
Saving corrections and resolving issues must atomically update canonical values, PO relationships, local search data, and audit events.
After a correction, refresh search and related documents without relying on a later AI rerun.

## 6. Exact PO relationships, search, and export

Implement exact PO equality through normalized relation keys, not full-text token matches or comma-separated custom-field text.
Preserve raw identifiers, leading zeros, meaningful suffixes, and alphabetic characters.
Normalize only approved whitespace and dash variants.
Validate the owner-approved identifier format without inventing a missing suffix or silently changing uncertain letters to digits.
The previous project's identifier format is not a generic requirement.
Offer prefix/partial lookup as a separate, clearly labeled search mode rather than conflating it with exact matching.

Support documents with no confirmed PO, multiple POs, multiple invoices/shipments per PO, and references to POs whose purchase-order document has not yet arrived.
A multi-PO document must appear once in results under every linked PO, with the matching relationship shown.
Keep provisional references visibly unconfirmed.
Related-document navigation uses direct shared PO links, not an unrestricted transitive graph that accidentally mixes whole PO files.

Provide combinable vendor, type, date/date-range, amount/amount-range, invoice/document ID, BOL, and shipment filters.
Search product identifiers in structured PO/invoice rows.
Support PRO and vendor/sales-order searches when those optional fields are actually indexed; do not make all Phase 2 extraction mandatory to expose their filters.
Index normalized PO keys, document links, common header filters, and product identifiers in PostgreSQL before introducing a separate search engine.

Return key metadata, processing/review/sync state, and previews from one search experience.
Use server-side pagination and stable ordering, avoiding the assistant's recorded first-25 queue limitation.
Include pending records only with explicit status and the same access checks as indexed records.

Export headers, PO links, rows, issues/status, and source/document identifiers through an authorized API and machine-readable download.
Preserve decimal precision and text identifiers; protect spreadsheet-oriented exports from formula injection.
The export is portable data, not an ERP posting interface.

## 7. Sequential implementation phases

Run one implementation agent at a time in this order:

**1. Baseline -> 2. Foundation -> 3. Separation -> 4. Headers and PO links -> 5. Rows -> 6. Review workspace -> 7. Search and export -> 8. Migration and operations -> 9. Acceptance**

Every phase depends on the preceding phase's completed exit gate.
This intentionally favors clean sequential handoffs over parallel implementation.
Do not launch all phases together or start a successor while its prerequisite is blocked.

### Shared agent brief

Give each agent this brief plus the assignment for exactly one phase below:

> Implement Phase N of `POC-Implementation-Plan.md`, not the whole plan.
> Read the full plan, inspect the current repository and previous phase's implementation, and preserve unrelated working-tree changes.
> Sections 1-6 define the shared behavior; your phase assignment defines your implementation boundary.
> Reuse the preceding phases' code, contracts, migrations, and tests rather than introducing a second implementation.
> Implement working behavior, run the focused checks for your phase, and stop at its exit gate.
> Do not replace required live integrations with success-shaped mocks or claim blocked checks passed.
> If a missing input or failed prerequisite blocks the exit gate, report the exact blocker and stop before the next phase.
> Do not delete/reimport the existing library, expose credentials, commit client data, or implement later-phase business features.
> Do not commit unless explicitly requested.
> Finish with the handoff format below.

**Required handoff:** Phase status (Complete or Blocked), changed paths, implemented interfaces/migrations/configuration, exact commands and outcomes, acceptance evidence, remaining blockers, and the next phase number.
Keep sensitive evidence in protected local storage and reference its location without copying document contents or credentials into the handoff.
Code, migrations, tests, and approved configuration must persist in the repository; completion must not depend on the agent's conversation history.
Use existing documentation for durable setup/contracts rather than adding a separate handoff document per phase.

Framework/runtime, identity integration, and business-rule decisions in section 10 require owner agreement at their relevant gate.
An agent may recommend a choice but must not silently lock in an unresolved consequential decision.
Estimate delivery only after Phases 1-2 establish the baseline and constraints.

### Phase 1: Verify fixtures, baseline, and implementation decisions

**Assignment:** Establish trustworthy inputs and integration contracts before application implementation.

**Inputs:** This published plan, an authorized existing or isolated library, and authorized local or synthetic source PDFs.
Private business documents may inform an owner-approved adaptation but are not required for generic setup.

**Work**

- Inventory actual Paperless versions/API behavior, source hashes and IDs, metadata, permissions, queue configuration, and current deployment without modifying documents.
- Verify Supplier A fixture page boundaries, BOL-to-page mapping, both PO relationships, required headers, and complete PO/invoice rows against originals.
- Add Supplier B/alternate-layout and difficult-scan coverage, plus real or clearly labeled synthetic Overstock Sheet and missing-PO cases.
- Create a versioned, non-sensitive fixture manifest/schema with protected local references for client evidence and sanitized/synthetic automated inputs.
- Validate authorized text/vision model connectivity and data-handling permission without exposing credentials.
- Obtain decisions for runtime/framework, authentication, PO namespace/normalization, currency rules, and reviewer roles; default unresolved missing-required-field exceptions to remaining in review.
- Agree API/data contracts for source/grouping identity, typed fields, rows, PO links, revisions, jobs, issues, and audit using section 3.

**Expected changes:** Fixture/test assets and concise baseline/contracts/setup information in the application area or existing technical documentation.
Do not change application behavior, prompts, or existing document metadata.

**Verification:** Validate manifest structure, inspect every acceptance fixture against its source, and minimally invoke the actual model and repository integrations.
Historical sample notes or mocked connectivity do not satisfy these checks.

**Exit gate:** Approved fixtures, confirmed integration access, and resolved foundational decisions allow Phase 2 to build without guessing business identity or infrastructure.
Unavailable client evidence must be explicitly identified; synthetic evidence cannot be called client-verified.

### Phase 2: Build the persistent application foundation

**Assignment:** Create one runnable document-processing application with the data, access, and job foundations required by all later phases.

**Inputs:** Phase 1 contracts, approved stack/identity decisions, and verified Paperless API.

**Work**

- Add API, worker, and minimal UI entry points in one application directory, with existing-style build/test commands and local Compose wiring.
- Add migrations for the section 3 records, decimal/text types, constraints, revisions, indexes, and a separate application database/user.
- Implement authenticated operator/viewer access, repository permission mapping, and protected source/PDF retrieval.
- Implement immutable source registration, hash verification, audit events, durable jobs, leases, bounded retries, and transactional outbox.
- Build the Paperless adapter for document/task lookup, authorized downloads, and explicit error mapping.
- Add health/readiness checks and server-side configuration validation; keep credentials and client runtime data out of source control.

**Expected changes:** Application scaffold, migrations, foundation tests, local `compose.yaml`, and minimal startup documentation.
Leave staging rollout and existing-library backfill to Phase 8.

**Verification:** Start through the documented local path, apply migrations to an empty test database, store/retrieve an authorized source unchanged, execute/recover a test job, and prove a viewer cannot mutate or retrieve an unauthorized source.

**Exit gate:** A real protected source-to-job-to-PDF vertical slice works after process restart, with persisted audit and no placeholder success responses.
Automatic separation/extraction is not required yet.

### Phase 3: Implement batch intake and document separation

**Assignment:** Turn uploaded sources into traceable logical documents before structured extraction.

**Inputs:** Phase 2 storage, jobs, adapter, permissions, and source/grouping contracts.

**Work**

- Implement batch PDF intake and a minimal upload/progress screen with source and logical-document counts.
- Analyze page content/orientation, propose boundaries, preserve continuation pages, and route ambiguous groups to review.
- Implement grouping revision APIs for split/merge/reorder, page-disposition validation, and derived logical PDFs.
- Ingest confirmed logical documents into Paperless and reconcile asynchronous task results before retrying.
- Audit exact reuploads without duplicate processing, retain annotated variants, and surface malformed/encrypted/unreadable inputs.
- Invalidate superseded grouping outputs and make grouping revisions available for the later review UI.

**Expected changes:** Intake/separation worker, grouping APIs, upload/progress UI, adapter extensions, and focused fixtures/tests.
Do not build the full correction workspace or header extractor here.

**Verification:** Upload the fixture batch through the UI; check original hashes, complete page coverage, confirmed BOL boundaries, multipage continuation, ambiguous grouping, exact reupload, and worker/task-timeout recovery.
Exercise grouping corrections through the API until Phase 6 provides their UI.

**Exit gate:** The verified Supplier A fixtures yield their independently checked logical documents with stable source-page lineage and no duplicates on retry.
Uncertain grouping stays visibly in review rather than silently proceeding as confirmed.

### Phase 4: Implement required headers and many-to-many PO links

**Assignment:** Persist validated header extraction and canonical PO relationships for all six types.

**Inputs:** Phase 3 logical documents and Phase 1 schemas/vendor/normalization decisions.

**Work**

- Add six-type classification with unknown/review handling and type-specific required-header schemas.
- Extract raw/normalized values, confidence availability, page/location evidence, and versioned run metadata.
- Implement vendor aliases and self-organization exclusion, label-anchored identifier discrimination, date/money validation, and explicit issues.
- Implement normalized many-to-many PO links with provisional/reviewed state, safe update transactions, and no fabricated suffixes.
- Implement header correction APIs, type-change rerun handling, optimistic concurrency, and preservation of reviewed values.
- Add idempotent provisioning and Paperless projections with explicit synchronization state and sole-writer rules.
- Align canonical type names and the conflicting GPT prompt aliases only after mappings exist, without treating assistant Apply as completion.

**Expected changes:** Classification/header extraction, PO-link services, provisioning, projection adapter, correction APIs, prompt changes where necessary, and tests.
Do not publish PO/invoice documents as complete until Phase 5 supplies their required row checks.

**Verification:** Run all six schemas on approved fixtures; test missing/handwritten values, `IN BODY`, multiple POs, wrong identifier labels, self-organization-as-vendor, reruns, conflicting edits, and projection failures.
Perform a live-model extraction comparison against the protected manifest.

**Exit gate:** Each required header is source-correct or explicitly flagged, the shared BOL has both active PO links, and reviewed corrections survive reload/rerun.

### Phase 5: Implement structured PO and invoice rows

**Assignment:** Add real child-row persistence, extraction, validation, and editing APIs.

**Inputs:** Phase 4 extraction runs, evidence, issues, correction/versioning infrastructure, and logical documents.

**Work**

- Implement PO/invoice table extraction using the section 2 row model and field-level provenance.
- Handle multipage tables, repeated headers, continuation rows, truncated output, and incomplete page coverage explicitly.
- Add row add/change/delete/split/merge APIs with stable IDs, ordering, decimal precision, audit, and concurrency guards.
- Validate row arithmetic and header totals with supported charges/rounding; create discrepancies rather than inventing balancing values.
- Preserve human-reviewed rows during reruns and provide an explicit comparison when row correspondence is uncertain.
- Integrate row completeness and unresolved row issues into the Indexed gate.

**Expected changes:** Row extractor, persistence/services, editing/comparison APIs, completeness validators, and focused tests.
Use APIs for verification; the full editable grid belongs to Phase 6.

**Verification:** Compare complete Supplier A and Supplier B fixture row sets with originals, including dense/rotated/multipage cases, fractional quantities/prices, row-boundary edits, reruns, and arithmetic exceptions.
Use live-model evidence as well as deterministic regression cases.

**Exit gate:** Structured PO/invoice rows are complete or explicitly in review, remain correct after API edits/reload/rerun, and cannot be mistaken for confirmed received quantities.

### Phase 6: Build the complete review workspace

**Assignment:** Make the preceding extraction and correction capabilities usable together beside the PDF.

**Inputs:** Phases 3-5 grouping, header, row, issue, audit, and correction APIs.

**Work**

- Add a filterable review queue with actionable issue reasons and affected field/row/page links.
- Build the side-by-side PDF workspace with navigation, zoom/rotation, editable headers, canonical type selection, and editable row grid.
- Add page grouping thumbnails/actions, PO-link correction, evidence-page navigation, and reliable source highlights when available.
- Wire type reruns and extraction comparisons to explicit acceptance without overwriting reviewed data.
- Implement issue resolution and indexing-quality publication with audit, unsaved-change protection, concurrency feedback, and visible sync failures.
- Keep operator/viewer behavior consistent and the PDF visible throughout corrections.

**Expected changes:** Review UI and only the API adjustments directly required to complete these workflows.
Do not introduce a second review-state model or a payment approval action.

**Verification:** Browser-test header/row/grouping correction, type change, rerun comparison, missing-required-field blocking, concurrent edits, audit history, reload persistence, and viewer restrictions.

**Exit gate:** An operator can resolve a real exception entirely through the UI and publish only a complete eligible document, with original evidence and auditable prior values preserved.

### Phase 7: Complete exact search, related navigation, and export

**Assignment:** Deliver one reliable retrieval experience over the corrected structured records.

**Inputs:** Phase 6 reviewed values, active PO relationships, rows, permissions, and workspace routes.

**Work**

- Add exact PO equality and separately labeled partial search, using canonical relation keys.
- Add combined header/date/amount/type/vendor filters, supported indexed identifiers, and row-product search.
- Add stable server-side pagination, result metadata/status/previews, and direct navigation into review.
- Add related documents based on direct shared PO links, showing which PO connects each result.
- Implement authorized header/link/row exports and API access with precision/text preservation and spreadsheet safety.
- Ensure corrections and superseded grouping changes immediately affect local retrieval without waiting for model reruns or Paperless projection.

**Expected changes:** Search/query indexes and APIs, search/related/export UI, and regression tests.

**Verification:** Prove the same BOL appears under both verified POs, similar identifiers do not match exact search, more than 25 results paginate, link corrections remove stale results, filters combine, and restricted records do not leak through counts/previews/exports.

**Exit gate:** A user retrieves the complete authorized PO file, opens its evidence, navigates related documents, and exports linked structured data without relying on full-text coincidence.

### Phase 8: Add safe migration, staging deployment, and recovery

**Assignment:** Make the completed application deployable and integrate existing records without destructive reimport.

**Inputs:** Phase 7 working application, the actual library inventory, and an isolated staging/restore target.

**Work**

- Implement section 8's checkpointed backfill with dry-run/change report, stable existing IDs, candidate legacy values, and superseded-parent handling.
- Rehearse backfill on an isolated copy before requesting approval for any existing-library mutation.
- Add application services/storage/health checks to `deploy\azure\compose.yaml` and pin the implementation baseline consistently.
- Extend backup/restore coverage to structured data, originals, repository state, mappings, and versioned configuration.
- Verify job leases, repository reconciliation, synchronization retry, access mapping, and rollback under process/dependency interruption.
- Add actionable job/run diagnostics and minimal setup, migration, restore, and operator instructions to existing documentation.

**Expected changes:** Migration/provisioning tooling, deployment configuration, backup/restore integration, and operations tests/documentation.
Do not modify existing client documents merely to demonstrate migration.

**Verification:** Dry-run/minimally invoke scripts from their documented shell, run backfill twice in isolation, interrupt/resume it, restore into a separate target, and confirm IDs, originals, permissions, corrections, rows, and PO links remain usable.
Never perform destructive restore tests against the active library.

**Exit gate:** A reproducible staging deployment and a verified isolated migration/restore rehearsal exist, with an explicit approval boundary for touching the real library.
Unapproved production/library changes are not required to pass this phase.

### Phase 9: Execute full acceptance and update the presenter handoff

**Assignment:** Demonstrate the integrated POC against every section 9 gate and fix integration defects within this scope.

**Inputs:** Phase 8 deployed isolated environment, approved manifest, and functioning live-model/repository access.

**Work**

- Run the fresh batch-to-separation-to-extraction-to-review-to-search journey through the real UI.
- Exercise all six types, both vendors/layouts, structured row corrections, shared BOL links, duplicates, permissions, export, and recovery.
- Record per-gate outcomes and measured extraction/search behavior against independently checked sources.
- Fix discovered integration defects and rerun affected checks; do not waive required gates because individual phases passed.
- Update `Demo-Script.md` to demonstrate only newly verified behavior and remove obsolete limitations only when their checks pass.
- Update the existing technical verification record with commands, versions, outcomes, and honest remaining limitations.

**Expected changes:** Any bounded integration fixes, final regression cases, and concise updates to the existing demo/technical documentation.
Do not expand into reconciliation, receiving semantics, or production workflow replacement.

**Verification:** Run the applicable automated checks and live-model/browser acceptance scenarios, including a new upload rather than only a prepared dataset.

**Exit gate:** Every section 9 gate has passing evidence and the updated runbook describes the persistent implementation accurately.
If any mandatory gate cannot be exercised or fails, report the POC as Blocked/incomplete and name that gate rather than declaring completion.

## 8. Existing-library migration and operations

Do not delete or reimport existing originals or discard current notes and metadata.
First inventory actual source hashes, IDs, types, fields, tags, permissions, and existing reviewed values.
Take a recoverable backup before schema/configuration changes.

Backfill application records using existing Paperless IDs and content hashes.
Retain legacy single-PO values as candidates with their origin recorded; validate them against source evidence rather than treating historical metadata as verified extraction.
Map legacy type names through an auditable migration and flag ambiguous cases.
For an existing mixed scan, preserve the original repository record as a source reference and mark it superseded in application results after its derived documents are accepted.
Prevent the combined parent from being counted as another active business document.

Run backfill in a dedicated namespace or staging workspace first and produce a change report before applying approved updates.
Checkpoint the process so interruption and restart are safe.
Rollback should restore the prior application/projection state while retaining originals and audit records, not erase newly captured evidence.

Enforce operator/viewer access at the API, job, PDF, search, related-document, and export layers.
Paperless access restrictions must propagate to the extension; a broad service token is not authorization for every user.
Keep credentials server-side, protect transport and storage, and confirm the permitted cloud-model data flow before sending documents.
Use visible structured errors and job/run IDs without logging secrets or unnecessary document content.
Back up and restore the application database, source storage, Paperless state, and mappings together so references remain usable.
Record processing latency, issue/failure rates, retry outcomes, and search latency without presenting a small POC as a production-scale assessment.

## 9. Acceptance and verification

Establish expected values from the original PDFs before using any sample numbers as assertions.
The existing notes are leads for ground-truth preparation, not independently reverified evidence.

| Gate | Required demonstration |
| --- | --- |
| Source integrity | Every uploaded original downloads byte-for-byte unchanged; every page has traceable mapping and disposition |
| Separation | Fixture source-file and logical-document counts match the independently reviewed page mapping; continuation pages remain together |
| Grouping correction | Split/merge/reorder correction preserves source history and removes stale active extraction/links |
| Six-type coverage | Each required type has correct headers or explicit review issues; obtain a real Overstock Sheet or label synthetic fixtures clearly |
| Required fields | Missing dates, blank/handwritten PO, self-organization-as-vendor, `IN BODY`, conflicting identifiers, and unknown types cannot look complete |
| Label discrimination | Supplier B fixture customer PO `<PO-B>` is not replaced by `<SUPPLIER-ORDER>`; invoice and shipment identifiers remain separate |
| Row completeness | Verified PO/invoice rows across pages, repeated headers, decimal prices, quantities, discounts, and totals are represented correctly or flagged |
| Row editing | Add/change/delete and row-boundary corrections persist after reload, preserve original extraction, and identify actor/time |
| Reruns and concurrency | Type correction uses its new schema; extraction reruns preserve reviewed values; competing edits do not silently overwrite |
| Multi-PO retrieval | The same shared fixture BOL appears under both independently checked PO references; removing a wrong link immediately fixes search and navigation |
| Search precision | Similar prefixes, missing/different suffixes, leading zeros, and partial queries do not create false exact matches |
| Search completeness | Combined filters, row-product search, pagination beyond 25 results, provisional states, and direct related navigation work |
| Duplicate/version handling | Exact reuploads are audited without accidental document duplication; both annotated pick-list scans remain distinct |
| Recovery | Model timeout/malformed or truncated output, repository failure, worker restart, and sync failure are visible and safely retryable |
| Permissions | Viewer cannot edit; restricted documents do not leak through PDFs, thumbnails, counts, links, search, history, or export |
| Export and restore | Headers, PO links, and rows retain stable identifiers and precision; restored data still opens its originals |
| End-to-end use | A fresh isolated batch reaches review/indexing through the real UI, with source evidence beside edits and persistent audit history |

Use focused unit tests for normalization, schemas, decimals, grouping invariants, state gates, and authorization.
Use adapter/database integration tests for repository task reconciliation, transactions, retries, projections, and migration.
Use browser tests for upload-to-review-to-search, row edits, page grouping, permissions, and reruns.
Run a separate live-model evaluation against the reviewed manifest across Supplier A, Supplier B, and difficult scans; deterministic mocks alone do not validate extraction.

Record classification, boundary/page coverage, required-field accuracy, missing-field detection, row completeness, PO-search precision/recall, and observed timings separately.
Require all named acceptance cases to pass; do not invent an overall accuracy percentage or latency promise without agreed targets.
A plausible summary or successful model response is not a substitute for persisted fields and rows.
Keep a prepared dataset as a disclosed presentation fallback, not as evidence that live ingestion passed.

## 10. Decisions and inputs needed

| Timing | Input or decision | Why it matters |
| --- | --- | --- |
| Before fixture approval | Owner-reviewed originals, complete PO/invoice rows, BOL page-to-identifier mapping, second-vendor examples, Overstock Sheet sample | Establishes trustworthy expected results and coverage |
| Before schema/API sign-off | PO namespace/uniqueness, valid normalization aliases, canonical vendor ownership, monetary/currency rules | Prevents incorrect cross-document links and irreversible normalization |
| Before review sign-off | Who can correct/publish; whether a permanently missing required value can ever be accepted and with what recorded exception | Defines a truthful Indexed gate |
| Before live extraction | Authorized model endpoint/access, supported vision behavior, permitted document data flow | Enables real quality validation without credential disclosure |
| Before deployment choice | Supported runtime/framework, authentication integration, target environment, backup owner | Finalizes the recommended application shape without silently choosing infrastructure |
| Before performance sign-off | Representative batch sizes/page counts, acceptable search/processing times, agreed measurement set | Makes performance acceptance measurable |
| Before future reconciliation only | Meaning of pick-list circles/cross-outs, actual receipt counts, partial/damaged delivery conventions | Does not block this POC and must not be guessed from annotations |

The POC is complete when the acceptance gates pass on a preserved, independently checked dataset and the fresh upload/review/search journey works end to end.
It is not complete when prompts improve, a report looks correct, or documents merely share a searchable PO string.
