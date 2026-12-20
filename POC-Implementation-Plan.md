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

### Backlog conventions

Task IDs are stable: `P<phase>-T<two-digit task>`.
Each table names a deliverable, contract or failure behavior, explicit prerequisites, and focused observable acceptance checks.
`None` means independent within that phase, not independent of the preceding phase's exit gate.
Every task inherits that gate; table order alone creates no dependency.
Complete all listed task prerequisites before starting a task and all tasks before claiming the phase exit gate.

Artifact names such as `source-store`, `grouping-api`, and `review-ui` are logical modules, not chosen repository paths or frameworks.
Operation names such as `correct-header`, `revise-grouping`, and `publish-document` describe API intent, not a predetermined HTTP route.
P1-T06 must map each logical artifact family below to actual repository paths and specify endpoint routes/methods or worker operations, request/response shapes, identifiers, access rules, revision guards, error/status contracts, and transaction boundaries before Phase 2 starts.
Keep those approved contracts in existing technical documentation and evolve them explicitly in the implementing phase.
Define only the records and fields needed by sections 2-6, not an exhaustive future schema.
Unresolved framework, identity, PO namespace, or other consequential contract decisions block sign-off rather than becoming implementation defaults.

The foundation's protected source/job/PDF slice is the first runnable increment.
Later phases extend it through confirmed grouping, validated headers, structured rows, review, and retrieval; none may label an incomplete PO/invoice as Indexed.
Acceptance checks below supplement, rather than replace, the phase verification and sections 8-9.

### Shared agent brief

Give each agent this brief plus the assignment for exactly one phase below:

> Implement Phase N of `POC-Implementation-Plan.md`, not the whole plan.
> Read the full plan, inspect the current repository and previous phase's implementation, and preserve unrelated working-tree changes.
> Sections 1-6 define the shared behavior; your phase assignment defines your implementation boundary.
> Execute the phase's stable task IDs against the approved logical-artifact/path and operation contracts.
> Verify the preceding exit gate and each task's explicit prerequisites; do not infer dependencies from table order.
> Reuse the preceding phases' code, contracts, migrations, and tests rather than introducing a second implementation.
> Implement working behavior, run the focused checks for your phase, and stop at its exit gate.
> Do not replace required live integrations with success-shaped mocks or claim blocked checks passed.
> If a missing input or failed prerequisite blocks the exit gate, report the exact blocker and stop before the next phase.
> Do not delete/reimport the existing library, expose credentials, commit client data, or implement later-phase business features.
> Do not commit unless explicitly requested.
> Finish with the handoff format below.

**Required handoff:** Phase status (Complete or Blocked), completed task IDs, blocked/unstarted task IDs and their missing prerequisites or decisions, changed paths, implemented interfaces/migrations/configuration, exact commands and outcomes, task-linked acceptance evidence, remaining blockers, and the next phase number.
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

**Task backlog**

| ID | Concrete artifact / operation | Contract or failure behavior | Within-phase prerequisites | Focused acceptance checks |
| --- | --- | --- | --- | --- |
| P1-T01 | `baseline-inventory` in existing technical documentation | Read-only inventory of versions, API/task/download behavior, hashes/IDs, metadata, permissions, queues, deployment and existing commands; no library mutation | None | Actual repository lookup and authorized download match recorded IDs/hash; restricted access and queue ownership recorded |
| P1-T02 | `fixture-manifest` schema and Supplier A expected records | Versioned protected source references, hashes, page dispositions, BOL-to-both-PO mapping, all required headers and complete PO/invoice rows; no private data committed | None | Owner checks every expected value/page against originals; manifest validation rejects missing coverage and distinguishes unavailable evidence |
| P1-T03 | Alternate-layout and exception `fixture-assets` / manifest entries | Supplier B label discrimination, difficult scans, all six types, missing-PO and annotated variants; synthetic evidence explicitly labeled | P1-T02 | Coverage matrix maps section 9 cases to sources and independent expectations; Overstock provenance clear; both layouts have full expected rows |
| P1-T04 | `integration-probe` commands and protected connectivity evidence | Obtain permitted data-flow approval before minimal actual text/vision calls; record capability/version and repository access failures without secrets | P1-T01 | Authorized model and Paperless calls succeed with documented commands; unsupported vision or absent permission blocks affected evidence |
| P1-T05 | Owner-approved `decision-record` | Resolve runtime/framework, identity/roles and permission mapping, PO namespace/normalization, vendor ownership, currency/decimal rules, upload limits and deployment target; absent exception policy keeps missing required values in review | P1-T01 | Named approvals support implementation; unresolved consequential choices listed as blockers, not assumed defaults |
| P1-T06 | `artifact-map` and exact API/data/worker contract documentation | Map foundation, intake, grouping, extraction, corrections, review, search/export and operations artifacts to real paths; define section 3 identities/records, six schema intents, null/decimal/evidence handling, access, revisions, atomic audit/outbox writes and retry keys | P1-T03, P1-T04, P1-T05 | Contract walkthrough covers a fresh upload, superseded group, competing correction, ambiguous row rerun and restricted search/export; exact operations and error shapes approved before coding |
| P1-T07 | `baseline-checks` and fixture/contract sign-off in existing documentation | Runnable manifest checks and integration probes; distinguish independent expected results, synthetic cases and historical leads | P1-T06 | Execute manifest validation and probes; every required input has approved evidence or a named blocker; no application/prompt/document changes |

**Expected changes:** Fixture/test assets and concise baseline/contracts/setup information in the application area or existing technical documentation.
Do not change application behavior, prompts, or existing document metadata.

**Verification:** Validate manifest structure, inspect every acceptance fixture against its source, and minimally invoke the actual model and repository integrations.
Historical sample notes or mocked connectivity do not satisfy these checks.

**Exit gate:** Approved fixtures, confirmed integration access, and resolved foundational decisions allow Phase 2 to build without guessing business identity or infrastructure.
Unavailable client evidence must be explicitly identified; synthetic evidence cannot be called client-verified.

### Phase 2: Build the persistent application foundation

**Assignment:** Create one runnable document-processing application with the data, access, and job foundations required by all later phases.

**Inputs:** Phase 1 contracts, approved stack/identity decisions, and verified Paperless API.

**Task backlog**

| ID | Concrete artifact / operation | Contract or failure behavior | Within-phase prerequisites | Focused acceptance checks |
| --- | --- | --- | --- | --- |
| P2-T01 | `app-scaffold`, API/worker/minimal UI entry points and local Compose config | One codebase and approved runtime; documented build/start commands; separate application database credentials; no staging rollout | None | Documented local command starts all entry points; UI reaches real API; no success-shaped stubs |
| P2-T02 | `foundation-migrations` for section 3 records | Immutable run snapshots, reviewed overrides, decimal/text cells, grouping/document revisions, active-link uniqueness, source hashes, job operation keys and audit/outbox constraints; no Paperless-owned table changes | P2-T01 | Empty database migrates; duplicate active link/job keys fail; decimals and leading-zero identifiers round-trip; reviewed data survives restart |
| P2-T03 | `paperless-adapter` lookup/task/download operations | Supported API only; distinguish forbidden/not-found, timeout, duplicate/trash and failed task outcomes; service credentials server-side | P2-T01 | Actual authorized document/task/download requests work; forbidden and timeout responses remain errors rather than empty successes |
| P2-T04 | `access-policy` and protected source/PDF operations | Approved identity integration; operator/viewer guards and repository permission mapping reusable by API, jobs and later query surfaces; fail closed on unresolved access | P2-T02, P2-T03 | Viewer mutation rejected; unauthorized source/PDF blocked despite broad adapter credentials; queued work cannot bypass mapped restrictions |
| P2-T05 | `source-store` registration/retrieval and upload-event persistence | Preserve immutable bytes and verify hash before acknowledgment/job enqueue; atomic registration/audit references; access-scoped hash reuse; storage failure leaves no acknowledged upload | P2-T02, P2-T04 | Authorized source downloads byte-identically after restart; failed write is explicit; another user's inaccessible matching hash exposes no source |
| P2-T06 | `job-runner` and transactional `outbox` | Stable operation keys, exclusive renewable leases, attempts/backoff/terminal failures and deliberate retry; canonical save/audit/outbox atomic, external calls outside database transaction | P2-T02, P2-T04 | Two workers cannot commit the same leased operation twice; crash/lease expiry recovers; rolled-back transaction creates no success audit or outbox |
| P2-T07 | `runtime-config`, health/readiness and structured diagnostics | Validate required server settings; report database/storage/repository dependencies without leaking credentials/content; distinguish running from ready | P2-T03, P2-T05, P2-T06 | Missing setting fails startup clearly; unavailable dependency fails readiness; logs expose safe operation IDs only |
| P2-T08 | Foundation integration tests and minimal protected-source UI route | Real source-to-job-to-PDF slice using approved contracts and persistent records; no automatic extraction yet | P2-T07 | Apply migrations, register source, execute/recover job, restart processes and open authorized PDF; deny viewer edit and unauthorized retrieval |

**Expected changes:** Application scaffold, migrations, foundation tests, local `compose.yaml`, and minimal startup documentation.
Leave staging rollout and existing-library backfill to Phase 8.

**Verification:** Start through the documented local path, apply migrations to an empty test database, store/retrieve an authorized source unchanged, execute/recover a test job, and prove a viewer cannot mutate or retrieve an unauthorized source.

**Exit gate:** A real protected source-to-job-to-PDF vertical slice works after process restart, with persisted audit and no placeholder success responses.
Automatic separation/extraction is not required yet.

### Phase 3: Implement batch intake and document separation

**Assignment:** Turn uploaded sources into traceable logical documents before structured extraction.

**Inputs:** Phase 2 storage, jobs, adapter, permissions, and source/grouping contracts.

**Task backlog**

| ID | Concrete artifact / operation | Contract or failure behavior | Within-phase prerequisites | Focused acceptance checks |
| --- | --- | --- | --- | --- |
| P3-T01 | `intake-api` batch/upload/progress operations | Apply approved file/page limits; preserve each source before enqueue; per-file outcomes and access-scoped exact-reupload events; annotated bytes remain distinct | None | Batch with valid, malformed/encrypted and exact-reuploaded PDFs reports each outcome; preservation failure never acknowledged; no duplicate processing |
| P3-T02 | `page-analysis-worker` and page-evidence records | Account for every page, including blank/unreadable/rotated; prefer adequate embedded text/OCR, selective orientation/vision; stage failures retained | P3-T01 | Rotated and blank fixtures have explicit dispositions; source unchanged; retry reuses stable analysis key without duplicate page records |
| P3-T03 | `grouping-proposal-worker` | Boundary evidence and continuation cues produce proposed ordered mappings; ambiguous groups blocked; shared BOL with multiple POs stays one group; no PO-only cross-upload merge | P3-T02 | Verified boundaries/terms pages match manifest; repeated header does not force split; uncertain boundary creates actionable issue |
| P3-T04 | `grouping-api` confirm/split/merge/reorder and `derived-pdf` writer | Revision-guarded ordered page mappings with accountable coverage; no silent loss/unrelated duplication; persist original/revised mappings and immutable derived artifacts | P3-T03 | API rejects omitted/duplicated pages and stale revision; corrected split/merge/reorder PDF matches requested pages; original hash retained |
| P3-T05 | `grouping-supersession` transaction and invalidation outbox | Atomically retire affected revisions, extraction eligibility, active links/search visibility and old projections; stale in-flight work cannot publish superseded results; retain history | P3-T04 | Correct confirmed grouping while work pending; old revision disappears from active queries, stale completion rejected and cleanup pending/failure visible |
| P3-T06 | `repository-ingest-worker` and adapter reconciliation operations | Submit only confirmed current groups; persist repository task IDs; reconcile timeout, existing/trash and duplicate outcomes before resubmitting; never delete/reimport to bypass rejection | P3-T05 | Lost response/worker restart resolves to one mapped repository document; failed/trash task has explicit outcome; superseded projection is not treated as current |
| P3-T07 | `upload-ui` and batch progress projection | Minimal upload and status display with separate source/logical counts, stage failures, review and repository sync state; authorized previews only | P3-T01, P3-T06 | UI upload shows mixed successful/review/failed results; counts update after grouping revision; restricted previews/counts omitted |
| P3-T08 | Intake/grouping/reconciliation regression fixtures and integration checks | Source/page lineage, duplicate and stale-operation invariants exercised through UI/API and actual repository adapter | P3-T07 | Supplier A batch matches independent mappings; ambiguous grouping remains review; exact reupload, annotated variants, API corrections and timeout recovery verified |

**Expected changes:** Intake/separation worker, grouping APIs, upload/progress UI, adapter extensions, and focused fixtures/tests.
Do not build the full correction workspace or header extractor here.

**Verification:** Upload the fixture batch through the UI; check original hashes, complete page coverage, confirmed BOL boundaries, multipage continuation, ambiguous grouping, exact reupload, and worker/task-timeout recovery.
Exercise grouping corrections through the API until Phase 6 provides their UI.

**Exit gate:** The verified Supplier A fixtures yield their independently checked logical documents with stable source-page lineage and no duplicates on retry.
Uncertain grouping stays visibly in review rather than silently proceeding as confirmed.

### Phase 4: Implement required headers and many-to-many PO links

**Assignment:** Persist validated header extraction and canonical PO relationships for all six types.

**Inputs:** Phase 3 logical documents and Phase 1 schemas/vendor/normalization decisions.

**Task backlog**

| ID | Concrete artifact / operation | Contract or failure behavior | Within-phase prerequisites | Focused acceptance checks |
| --- | --- | --- | --- | --- |
| P4-T01 | `classification-schemas` and six header response validators | Exactly section 2 types and required headers; nullable unavailable values, evidence/confidence availability and unknown review outcome; Packing Slip input alias only | None | Valid/invalid payloads tested for each type; unsupported type creates review, missing required value cannot appear complete |
| P4-T02 | `header-extraction-worker` and immutable run persistence | Validate model response before candidate persistence; capture grouping hash and model/prompt/schema/extractor versions; reject stale grouping, malformed/truncated output and incomplete page coverage | P4-T01 | Actual approved model run persists versioned candidates/evidence; timeout/schema failure creates retryable failure or issue, never valid-looking partial result |
| P4-T03 | `header-normalizers`, vendor/alias records and issue validators | Owner-approved PO/currency rules; raw values retained; label-separated identifiers, source dates, self-vendor exclusion and placeholders treated per sections 2/5/6 | P4-T02 | Supplier B PO differs from supplier order; `IN BODY`, missing date, handwriting/conflicts and own identity remain review; no invented currency/suffix |
| P4-T04 | `po-link-store` and replace/correct-link operations | Zero/multiple provisional or reviewed links; unique active document/key, namespace per approved contract; revision-guarded canonical links/local lookup/audit/outbox transaction | P4-T03 | Shared BOL retains both links; duplicate key creates no duplicate result; removing link is immediately visible locally; rollback leaves no partial audit/link change |
| P4-T05 | `header-correction-api` and issue mutations | Authorized revision-guarded typed edits/resolutions; atomic fields, affected PO links, local search data, audit and outbox; save distinct from synchronization | P4-T04 | Competing edits return conflict with current revision; rejected save changes nothing; accepted save survives reload with before/after and actor |
| P4-T06 | `type-rerun` and candidate-comparison operations | Type change selects new schema, archives incompatible candidates, revalidates reviewed values and queues versioned rerun; explicit comparison acceptance required to replace reviewed values | P4-T05 | Type correction invokes correct validator; rerun leaves reviewed values untouched until acceptance; stale acceptance conflicts and invalid fields block completion |
| P4-T07 | `repository-provisioning` / projection worker and ownership config | Idempotent canonical type/vendor mappings; one writer per projected field/status; outbox applies only current revisions, sync pending/failed separate; disable competing automatic jobs | P4-T04 | Provision twice without duplicate mappings; failed projection retains local correction with failed sync; stale queued projection cannot restore wrong type/PO |
| P4-T08 | GPT alias/custom-field prompt integration and manual-use setup | Change conflicting aliases only after canonical mappings/storage exist; keep assistants manual, multi-PO relationships authoritative in application, Apply not an Indexed gate | P4-T07 | Alias fixture maps to six canonical types; multi-PO document not forced into single-field authority; automatic ownership configuration checked |
| P4-T09 | Header/link/transaction tests and live extraction evaluation | All six schemas and approved fixtures; PO/invoice publication blocked until Phase 5 row completeness; no fabricated confidence | P4-T06, P4-T08 | Compare live values with manifest; test conflicting edits, rollback, rerun preservation, two-PO BOL and projection failures; unknown confidence displayed unavailable |

**Expected changes:** Classification/header extraction, PO-link services, provisioning, projection adapter, correction APIs, prompt changes where necessary, and tests.
Do not publish PO/invoice documents as complete until Phase 5 supplies their required row checks.

**Verification:** Run all six schemas on approved fixtures; test missing/handwritten values, `IN BODY`, multiple POs, wrong identifier labels, self-organization-as-vendor, reruns, conflicting edits, and projection failures.
Perform a live-model extraction comparison against the protected manifest.

**Exit gate:** Each required header is source-correct or explicitly flagged, the shared BOL has both active PO links, and reviewed corrections survive reload/rerun.

### Phase 5: Implement structured PO and invoice rows

**Assignment:** Add real child-row persistence, extraction, validation, and editing APIs.

**Inputs:** Phase 4 extraction runs, evidence, issues, correction/versioning infrastructure, and logical documents.

**Task backlog**

| ID | Concrete artifact / operation | Contract or failure behavior | Within-phase prerequisites | Focused acceptance checks |
| --- | --- | --- | --- | --- |
| P5-T01 | `row-store` persistence and PO/invoice response schemas | Stable internal row IDs separate from printed numbers; ordered rows/pages, typed decimal cells, field evidence, immutable candidates and reviewed overrides; other types' row extraction remains later | None | Persist fractional quantities/high-precision prices and null optional cells without loss; original candidates immutable; no inferred received quantities |
| P5-T02 | `table-extraction-worker` | Repeated headers/subtotals not items; continuation rows/pages accounted for; detect truncation and incomplete table/page coverage; stale runs cannot activate rows | P5-T01 | Dense/rotated/multipage fixtures produce full expected rows or blocking issues; truncated response cannot silently activate partial table |
| P5-T03 | `row-edit-api` add/change/delete/split/merge | Explicit ordered resulting rows and value assignments for split/merge, no guessed arithmetic allocation; revision-guarded rows/issues/local product index/audit/outbox transaction with preserved prior IDs/history | P5-T01 | Each mutation persists after reload; split/merge preserves lineage/order and specified decimals; conflict/invalid edit rolls back all effects |
| P5-T04 | `row-validation` arithmetic and discrepancy issues | Decimal computations with distinct discount percent/amount and currency context; supported charges/rounding explain totals, otherwise discrepancy; no fabricated adjustment rows | P5-T02, P5-T03 | Fractional/discount fixtures calculate correctly; unsupported total difference creates issue; absent optional bin/weight cells do not block |
| P5-T05 | `row-rerun-comparison` propose/accept operations | Keep reviewed rows intact; explicit reviewer correspondence for ambiguous matches, additions/deletions and split/merge changes; revision-checked acceptance revalidates and audits | P5-T02, P5-T03 | Rerun after row-boundary edit shows prior/proposed rows without auto-overwrite; ambiguous mapping requires choice; stale comparison acceptance rejected |
| P5-T06 | `completeness-gate` and publish eligibility operation | One business state per active document; required headers, acceptable PO/invoice coverage, reviewed values and blocking issues gate Indexed; unresolved mandatory information remains review absent approved exception | P5-T04, P5-T05 | Complete reviewed fixture eligible; missing row/page, unresolved arithmetic issue, missing PO or stale grouping ineligible; note/manual Apply cannot bypass |
| P5-T07 | Row API/database regression tests and live-model row evaluation | Compare complete row sets, not summaries; cover edits, concurrency, reruns and gate transitions across both layouts | P5-T06 | Live Supplier A/B rows checked against originals; add/change/delete/split/merge and conflicting API edits tested; reviewed rows remain after reload/rerun |

**Expected changes:** Row extractor, persistence/services, editing/comparison APIs, completeness validators, and focused tests.
Use APIs for verification; the full editable grid belongs to Phase 6.

**Verification:** Compare complete Supplier A and Supplier B fixture row sets with originals, including dense/rotated/multipage cases, fractional quantities/prices, row-boundary edits, reruns, and arithmetic exceptions.
Use live-model evidence as well as deterministic regression cases.

**Exit gate:** Structured PO/invoice rows are complete or explicitly in review, remain correct after API edits/reload/rerun, and cannot be mistaken for confirmed received quantities.

### Phase 6: Build the complete review workspace

**Assignment:** Make the preceding extraction and correction capabilities usable together beside the PDF.

**Inputs:** Phases 3-5 grouping, header, row, issue, audit, and correction APIs.

**Task backlog**

| ID | Concrete artifact / operation | Contract or failure behavior | Within-phase prerequisites | Focused acceptance checks |
| --- | --- | --- | --- | --- |
| P6-T01 | `review-queue-api/ui` with issue filters and targets | Paginated authorized active documents, actionable issue reasons and field/row/page routes; reuse existing business/sync states, no second state model | None | Missing header/row/grouping issues open correct target; restricted documents absent from rows/counts; mixed batch states visible |
| P6-T02 | `document-workspace` PDF/evidence pane | Authenticated original/derived PDFs and thumbnails; navigation, zoom/rotation and available OCR selection; reliable coordinates only, otherwise page reference | None | Field/row evidence opens correct page beside content; no fabricated highlight/confidence; viewer cannot load restricted PDF/thumbnail |
| P6-T03 | `header-editor`, `po-link-editor` and type/rerun comparison UI | Typed correction forms call revision APIs; explicit accept/reject for proposed header/type changes; expose conflicts, validation and unsaved-change warnings | P6-T02 | Edit header/remove wrong PO, reload and inspect audit; type rerun preserves reviewed values until acceptance; concurrent edit shows resolution feedback |
| P6-T04 | `row-grid` and row comparison UI | Add/change/delete/split/merge with explicit cell assignments/order; decimal strings without browser rounding; evidence and ambiguous rerun correspondence controls | P6-T02 | All row mutations persist; fractional values unchanged; ambiguous rerun cannot be silently applied; PDF stays visible |
| P6-T05 | `grouping-editor` thumbnails and revision controls | Confirm/split/merge/reorder through existing APIs; show superseded revision history and invalidated results; no automatic merge by PO | P6-T02 | Correct boundary through UI; every source page accounted for; old rows/links not displayed as current; blocked/stale revision explained |
| P6-T06 | `issue-resolution`, publish/history and sync-status UI | Server-enforced eligibility and role checks; atomic resolution/publish audit, conflict feedback, visible local-save versus pending/failed projection and deliberate retry | P6-T01, P6-T03, P6-T04, P6-T05 | Missing required field blocks publish; eligible operator publishes with audit; viewer mutation rejected server-side; sync failure does not undo or mislabel local save |
| P6-T07 | Review browser/API acceptance suite | Use persistent real API/database state and authorized evidence, including concurrent sessions; no payment approval workflow | P6-T06 | Resolve real exception entirely in UI; exercise grouping, rows, type comparisons, unsaved navigation, reload, history and viewer restrictions |

**Expected changes:** Review UI and only the API adjustments directly required to complete these workflows.
Do not introduce a second review-state model or a payment approval action.

**Verification:** Browser-test header/row/grouping correction, type change, rerun comparison, missing-required-field blocking, concurrent edits, audit history, reload persistence, and viewer restrictions.

**Exit gate:** An operator can resolve a real exception entirely through the UI and publish only a complete eligible document, with original evidence and auditable prior values preserved.

### Phase 7: Complete exact search, related navigation, and export

**Assignment:** Deliver one reliable retrieval experience over the corrected structured records.

**Inputs:** Phase 6 reviewed values, active PO relationships, rows, permissions, and workspace routes.

**Task backlog**

| ID | Concrete artifact / operation | Contract or failure behavior | Within-phase prerequisites | Focused acceptance checks |
| --- | --- | --- | --- | --- |
| P7-T01 | `search-index-migrations` and exact/partial search API | Approved normalized relation equality versus separately selected partial mode; combine section 6 filters and structured product queries; optional identifiers only when indexed; active revisions only | None | Leading zeros/suffix variants produce no false exact match; shared BOL returned once per PO query; correction/supersession reflected without rerun/sync |
| P7-T02 | `search-result-api` pagination, counts and preview contracts | Stable server-side ordering with tie-breaker; access filtering before counts/pagination; explicit pending/provisional/review/sync states; protected preview references | P7-T01 | More than 25 authorized results paginate without repeats on unchanged dataset; combined filters work; restricted records absent from counts/previews |
| P7-T03 | `related-documents-api` | Only direct shared active PO links, deduplicated documents with matching relationships and provisional labels; same access policy as search | P7-T01 | Multi-PO BOL shows both direct links; no unrelated transitive PO file; removed wrong link immediately removes relationship; restricted links hidden |
| P7-T04 | `export-api` and machine-readable/spreadsheet serializers | Authorized headers/links/rows/issues/status/source IDs; decimal precision and text identifiers preserved; explicit spreadsheet-safe text encoding, no ERP posting | P7-T02, P7-T03 | High-precision decimals and zero-prefixed IDs round-trip; formula-triggering text cannot execute in spreadsheet output; restricted rows/links not exported |
| P7-T05 | `search-ui`, related navigation and export download controls | Clearly labeled exact/partial modes, combined filters, stable paging and metadata; open existing workspace; pending/unconfirmed status explicit | P7-T02, P7-T03, P7-T04 | Retrieve both verified PO files and same BOL, open evidence, navigate related documents and download scoped export from one experience |
| P7-T06 | Query/export authorization and retrieval regression suite | Test correction/supersession propagation, precision, pagination and all retrieval surfaces against database-backed cases | P7-T05 | Similar PO does not exact-match; filters/product search work beyond 25; unauthorized counts/PDFs/previews/history/related/export leak nothing; formula and decimal cases pass |

**Expected changes:** Search/query indexes and APIs, search/related/export UI, and regression tests.

**Verification:** Prove the same BOL appears under both verified POs, similar identifiers do not match exact search, more than 25 results paginate, link corrections remove stale results, filters combine, and restricted records do not leak through counts/previews/exports.

**Exit gate:** A user retrieves the complete authorized PO file, opens its evidence, navigates related documents, and exports linked structured data without relying on full-text coincidence.

### Phase 8: Add safe migration, staging deployment, and recovery

**Assignment:** Make the completed application deployable and integrate existing records without destructive reimport.

**Inputs:** Phase 7 working application, the actual library inventory, and an isolated staging/restore target.

**Task backlog**

| ID | Concrete artifact / operation | Contract or failure behavior | Within-phase prerequisites | Focused acceptance checks |
| --- | --- | --- | --- | --- |
| P8-T01 | `backup-restore` tooling and isolated-target guard config | Consistent recoverable database/source/Paperless/mapping/versioned-config backup before schema/config changes; explicit isolated restore target; protect secrets and originals | None | Documented shell invocation creates readable backup manifest; restore command refuses active target; restore into separate target opens source with matching hash |
| P8-T02 | `backfill-tool` inventory/dry-run/apply/resume operations | Section 8 stable IDs/hashes, legacy candidates/provenance, auditable aliases and ambiguous issues; checkpoints/idempotent keys, accepted derived groups supersede parent only in application; explicit approval boundary | P8-T01 | Dry-run reports changes without writes; isolated double-run creates no duplicate records; interrupted run resumes; notes/metadata/original IDs intact |
| P8-T03 | `staging-deploy` in `deploy\azure\compose.yaml` and version/config manifest | Pin baseline consistently; application API/worker, separate credentials, persistent storage, transport/access and health checks; no competing automatic extraction | P8-T01 | Clean isolated deployment follows documented commands; readiness works; versions/storage/ownership match approved baseline; credentials absent from source/client |
| P8-T04 | `migration-rollback` tooling and isolated rehearsal evidence | Restore prior canonical/projection state without erasing originals or audit/new evidence; preserve permission mapping and reviewed values; no deletion/reimport workaround | P8-T02, P8-T03 | Backfill then rollback/restore in isolation; stable IDs, rows, PO links, permissions and originals usable; superseded parent not counted active |
| P8-T05 | Recovery fault-injection integration checks | Interrupt worker/lease, model, database and repository/sync calls; reconcile submitted tasks before retry; stale revisions fenced and terminal retries deliberate | P8-T03 | Recovered job produces one document/row/link set and truthful audit; local correction remains during sync failure; permission change prevents unauthorized work |
| P8-T06 | `operations-diagnostics` and existing setup/migration/restore/operator documentation | Safe job/run IDs, stage errors, latency/issue/retry/search metrics; exact shell commands, backup owner and approval boundary; no content/secrets in logs | P8-T04, P8-T05 | Operator locates failed run and deliberately retries; documented restore/rollback commands actually run; small-POC metrics labeled observational |
| P8-T07 | Isolated migration/deployment/restore acceptance record | Consolidate real evidence with target IDs and protected references; real-library mutation requires separate approval and is not phase completion criterion | P8-T06 | Dry-run, double-run, interrupted resume, fault recovery and separate restore all evidenced; original hashes/permissions/reviewed rows/links checked after restore |

**Expected changes:** Migration/provisioning tooling, deployment configuration, backup/restore integration, and operations tests/documentation.
Do not modify existing client documents merely to demonstrate migration.

**Verification:** Dry-run/minimally invoke scripts from their documented shell, run backfill twice in isolation, interrupt/resume it, restore into a separate target, and confirm IDs, originals, permissions, corrections, rows, and PO links remain usable.
Never perform destructive restore tests against the active library.

**Exit gate:** A reproducible staging deployment and a verified isolated migration/restore rehearsal exist, with an explicit approval boundary for touching the real library.
Unapproved production/library changes are not required to pass this phase.

### Phase 9: Execute full acceptance and update the presenter handoff

**Assignment:** Demonstrate the integrated POC against every section 9 gate and fix integration defects within this scope.

**Inputs:** Phase 8 deployed isolated environment, approved manifest, and functioning live-model/repository access.

**Task backlog**

| ID | Concrete artifact / operation | Contract or failure behavior | Within-phase prerequisites | Focused acceptance checks |
| --- | --- | --- | --- | --- |
| P9-T01 | `acceptance-run` manifest-to-section-9 gate matrix and commands | Use deployed isolated environment, approved expectations, fresh batch and real model/repository/browser; record versions and protected evidence; unavailable mandatory case blocks completion | None | Every named gate has a runnable scenario/source; six types, both layouts and synthetic labels covered; no prepared-data or mocked integration substitution |
| P9-T02 | Fresh upload/separation/extraction/review browser and live-model execution | Byte-preserved sources through grouping, headers/rows, corrections, type reruns/comparisons and gated publish; measure boundary/field/row outcomes separately | P9-T01 | Compare all source pages and complete expected rows; exercise split/merge/reorder, row edits, concurrent saves and missing-field block with persisted audit |
| P9-T03 | Retrieval/security/recovery/export/restore acceptance execution | Verified two-PO BOL, exact versus partial, combined filters and paging; duplicates/annotated variants; permission checks on every surface; real interruptions and isolated restore | P9-T01 | All corresponding section 9 gates pass; wrong link disappears immediately; restricted counts/history/downloads absent; exports preserve decimals/text and resist formulas |
| P9-T04 | Bounded integration fixes and regression tests in affected modules | Fix only defects exposed by acceptance; record affected task/gate and rerun failed plus coupled scenarios; never waive gates or expand later features | P9-T02, P9-T03 | All discovered in-scope failures resolved and rerun evidence linked; if none, record no fixes required; unresolved mandatory failure remains Blocked |
| P9-T05 | Updated `Demo-Script.md` and existing technical verification record | Demonstrate only freshly verified behavior; document commands/versions/per-gate outcomes, observed metrics and honest limitations; fallback explicitly disclosed | P9-T04 | Presenter commands/routes reproduce persistent implementation; obsolete limitation removed only with passing evidence; no sensitive contents/credentials copied |
| P9-T06 | Final phase/task and gate handoff in existing format | Complete only with every section 9 gate evidenced; identify blocked task/gate/decision otherwise; no separate handoff file or accuracy/latency claims without agreed targets | P9-T05 | Audit gate matrix against actual automated/live/browser outcomes and documentation; fresh journey and restore evidence present; completed/blocked task IDs reported truthfully |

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
