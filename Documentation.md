# Document classification and extraction

## Isolated synthetic lab

The `app` workspace is separate from the shared Paperless installation and the historical Phase 1 record below.
Use synthetic PDFs only.
**Already provisioned:** open [Document lab](http://127.0.0.1:58080/) directly if running.
Do not reseed, reset accounts or launch duplicate workers.
**One command:** from `app`, run `.\start-lab.ps1` (or double-click `start-lab.cmd`). It starts Docker Desktop if needed, the database (applying pending migrations), the repository, the web server, worker and sync, logs to `.local\logs`, and stops them all on Ctrl+C. Add `-NoRepository` for the database-only lab, `-KeepContainers` to leave Docker up, or run `-Stop` to clean up after a closed window. The manual steps below remain equivalent.
To resume the repository-enabled lab with both Compose stacks already healthy, open three PowerShell terminals in `app`.
In **each**, set `$env:LAB_ENABLE_REPOSITORY='1'` and `$py='.\.venv\Scripts\python.exe'`, then run one command per terminal:

```powershell
& $py manage.py runserver 127.0.0.1:58080 --insecure --noreload
& $py manage.py worker
& $py manage.py sync_lab --watch
```

**New local-only installation:** from the repository root in PowerShell with Python 3.11, Docker Desktop and Node 22:

```powershell
Set-Location .\app
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements.txt -r requirements-ocr.txt
npm.cmd ci
& $py setup_lab.py
docker compose --env-file .local\lab.env up --wait db
& $py manage.py migrate
& $py manage.py rehearse --apply
& $py manage.py lab_accounts
& $py manage.py runserver 127.0.0.1:58080 --insecure --noreload
```

Open `http://127.0.0.1:58080/` as `lab-operator`.
`lab_accounts` provisions local identities and resets their lab grants.
Use only on the dedicated synthetic installation.
Keep initial passwords private in the indicated protected directory, rotate with `& $py manage.py changepassword USERNAME` and remove the initial password file after rotation.
The development server's `--insecure` flag serves local static assets with Django debug mode off; never expose this server externally.
For new uploads, run `.\.venv\Scripts\python manage.py worker` from `app` in another terminal, or add `--once` to drain the queue.
Run `manage.py rehearse` without `--apply` to preview missing fixtures.
The **Batches** page shows live worker progress (pages read, then documents extracted) and refreshes a batch when its files finish; no manual refresh is needed.
The local parser targets two synthetic layouts, not arbitrary vendor forms.
Optional Windows English OCR verifies the synthetic continuation against a rendered layout; image-only pages remain review items.
Intake records the quarter turn that shows each page upright, whatever its shape: from the direction of the text layer, or for scans by reading the page at each turn and keeping the one with the most word-like text (no model downloads). Review opens pages at that turn. A scan whose best turn barely wins is flagged `orientation_uncertain`; blank scans keep their own turn. The source PDF is never rewritten, and sources analysed earlier keep the previous review-time detection.
`manage.py suggest_synthetic <document-uuid>` uses the configured model only for hash-allowlisted synthetic Supplier A/B source text, never reviewer edits.
It creates a comparison proposal, not an approval.

### Scanned stacks and QR stickers

Upload a whole scanned stack as one PDF. Put a QR sticker (or stamp) on the **first page of each document**; the worker starts a new document at every page carrying one and keeps that page in the document.
Print numbered stickers from **Print numbered QR stickers** on the Batches page (`/intake/stickers.pdf?start=1&count=30`, Avery 5160 layout, up to 3000 per file). Payloads are `DLAB-DOC:<n>`; a bare `DLAB-DOC` also works but skips the numbering check. Other QR codes on a page are ignored.

QR boundaries are auto-confirmed and extracted without a grouping review, unless the stickers disagree with themselves:

| Condition | Result |
|---|---|
| First page of the stack has no sticker | Those leading pages become one document flagged *Ambiguous boundary* |
| Numbered stickers skip (`2` then `4`) | The segment before the gap is flagged: it may hold two documents |
| Numbered stickers repeat or go backwards | Both segments are flagged |
| **Expected documents** (optional, one PDF per upload) differs from the group count | Every group is flagged, even if no QR stickers are readable |

Enter **Expected documents** to catch a missing final sticker, which leaves no gap in the numbering.
Flagged segments show the reason and wait for **Confirm or correct page grouping** in Review.
A PDF without any readable DLAB sticker uses content-based splitting.
Stacks have no page limit; the per-PDF upload cap is `LAB_MAX_UPLOAD_MIB` in `.local\lab.env` (default 512, at most 1000 because originals are stored in PostgreSQL). The worker renews its lease with every progress report, so long stacks are not reclaimed mid-run.
With stickers marking boundaries, the scanner's blank-page removal can stay on (blank duplex backs otherwise become pages flagged `blank`).

Build a synthetic stack and its answer key with `& $py manage.py build_stack .local\stack.pdf --documents 100`. Add `--scan` for image-only pages (offline OCR), `--unstickered 3 17` to drop stickers, `--plain` for unnumbered stickers, and `--seed` to vary the order. Measured on this machine: 300 documents / 383 digital pages analyzed in 7 s; 100 documents / 129 scanned pages in 11 s with Windows OCR; both split exactly.

### Optional repository and recovery

`setup_repository.py` requires locally cached Redis 8 and the Paperless digest in `app\compose.repository.yaml`.
Run the following from `app` using `$py` above.

```powershell
& $py setup_repository.py smoke
& $py setup_repository.py setup
$env:LAB_ENABLE_REPOSITORY = '1'
& $py manage.py backfill_lab
& $py manage.py backfill_lab --apply
& $py manage.py lab_accounts
```

Restart the server in this shell and use `laboperator` (no hyphen), the separate identity mapped to explicit repository grants.
The importer verifies mapped originals and requires `--accept-mixed <preview-fingerprint>` with `--apply` for mixed records.
Run `manage.py sync_lab` to advance pending approvals one step at a time.
Use `--retry <projection-uuid>` for a known task or linked document failure.
For an uncertain upload without a stored task, identify the completed submission and add `--task-id <completed-task-uuid>` instead of resubmitting.

For a scheduled offline backup, stop the web server and both workers, then run `& $py setup_repository.py stop` before `& $py recovery.py backup --repository`.
Use `& $py recovery.py restore-copy <backup-uuid>` to restore into new database and volume names without replacing the live lab.
Omit `--repository` for a database-only backup.
Protect `.local` separately, including the environment, token, mappings, task markers and backups.
Stop the lab database with `docker compose --env-file .local\lab.env stop db`.

### Synthetic acceptance boundary

**2026-12-15 · Phase 9: Blocked for full acceptance.** Schema `0005`; Python 3.11.9, Django 5.2.20, Node 22.11.0, Playwright 1.66.0, Edge 159.0.4402.55.
From `app` in a separate shell with Edge installed, run the mutation suite on Django's disposable `test_documents` database:

```powershell
$env:LAB_ENABLE_REPOSITORY='0'
$env:LAB_BROWSER='1'
.\.venv\Scripts\python manage.py test
```

78 tests passed in 24.708 s, including `browser.cjs` on a fresh Django live server.
See the [synthetic walkthrough](Demo-Script.md#synthetic-workspace-walkthrough).
For the live comparison, export unfiltered JSON as `lab-operator`, match `phase1\fixtures\manifest.json` by filename and page list, compare `doc_type`, `links`, scalar headers, ordered row cells and source pages, and hash each **Open PDF** original. These are authored synthetic expectations, not independent approval.

| Section 9 gates | Observed result and evidence boundary |
| --- | --- |
| Source integrity; separation | All five seeded originals matched SHA-256. 25 pages covered once; 20 expected groups plus two review records for blank/ambiguous pages. |
| Six-type coverage; required fields; label discrimination | Both layouts and all six types including synthetic Overstock Sheet. 20/20 type outcomes including unknown; 95/95 expected header entries including missing values. All ten empty entries were on flagged documents; 10/22 documents had issues. See `test_extraction` and `test_headers`. |
| Row completeness | All 38 expected rows matched cells and primary-page evidence. Live `synthetic-comparison-v3` matched both suppliers' selected PO and invoice headers and 35 rows, including Supplier B's OCR-assisted continuation. Retired v2 misassigned invoice quantity. |
| Grouping correction; row editing; reruns and concurrency; end-to-end use | Test Edge uploaded Supplier A and exceptions, exercised type comparison, row correspondence, split/merge/reorder, invalid and missing values, competing saves, approval, audit, search, export and page split. A fresh browser upload of the synthetic pick list was indexed and published through the running lab. |
| Multi-PO retrieval; search precision and completeness | Exact document IDs matched every expected set: `000123-A` 9, `000124-A` 4, `00B-007-Z` 3 (108, 108, 105 ms respectively, single local browser navigations). Same BOL under both A keys. `00012` exact 0 versus partial 12. `test_search` covers link removal, combined/product filters and paging beyond 25. |
| Duplicate/version handling | Both pick-list variants retrieved. Exact reupload and audit exercised on the test database. |
| Permissions | Live viewer could read 22 but not edit; restricted account saw zero, empty exports and denied PDF, review and batch access. Repository operator saw 11 and could open editable review. No browser page errors. See `test_search`, `test_workflow` and `test_lab_accounts` for additional access checks. |
| Recovery; export and restore | Live filtered CSV and JSON preserved PO text and price `1.2345`. The restored service returned all nine pre-publication originals byte-for-byte with expected grants. A restarted sync worker resumed the saved pick-list task; replay skipped all ten records. This tests a restart after persistence, not a lost submission response. |

P9-T01–T03 remain partial pending independent Phase 1 approval and representative scan evaluation.
P9-T04 addressed derived-original replay and invoice quantity mapping.
P9-T05–T06 cover the synthetic handoff only.
Production role mapping, migration, deployment and performance targets remain open.

## Historical stack research

Research started on 2026-10-11 with the [README-linked guide](https://technotim.com/posts/paperless-ngx-local-ai/); deployed-app testing is recorded under [Demo verification](#demo-verification-2026-11-16).
Proposed schemas and workflows below are not installed unless explicitly identified as current configuration.
Upstream `main` documentation can describe features newer than the installed image; verify controls before adopting them.

## What each service does

The roles overlap. Paperless-ngx already extracts text and stores documents. Paperless-AI analyzes that text for metadata. Paperless-GPT adds vision OCR **and** metadata extraction. OCR produces searchable document content; structured extraction turns that content into named values or item records. Better OCR alone does not create an invoice database. The [README-linked guide](https://technotim.com/posts/paperless-ngx-local-ai/) describes both supplemental services as metadata writers and GPT as the vision OCR component.

| Requirement | Paperless-ngx | Paperless-AI | Paperless-GPT |
| --- | --- | --- | --- |
| Document type | Stores the classification | Can assign it | Can suggest/assign it |
| Custom header fields | Stores typed values | Can fill existing fields; confirmed in source | Select target fields and generate values |
| Different fields by document type | Attach only applicable fields; workflows can help | Conditional prompt with a global field list | Conditional prompt; newer AI Workflows offer category-specific prompts |
| Repeating line items | No documented native item table | No documented child-record persistence | No documented child-record persistence |
| Improved image text extraction | Built-in OCR | Uses existing content | Vision OCR |

The table combines the sources cited in the sections below. The line-item limitation is an assessment of the documented data model and integrations, not a claim that an LLM cannot read a table.

## Paperless-ngx: define the data first

Create document types such as `Invoice`, `Purchase Order`, `Receipt`, and `Contract` under **Manage**. Create custom fields separately, choosing their types before use. Fields are optional attachments to individual documents, not a required schema owned by a document type. A field cannot repeat on the same document. Supported types include Text, Date, Number, Monetary, URL, and Document Link. Document Link relates complete documents; it does not represent invoice rows. See [custom fields](https://github.com/paperless-ngx/paperless-ngx/blob/dev/docs/usage.md#custom-fields).

Suggested starting schema (a design proposal for this stack):

| Document type | Custom fields | Suggested data types |
| --- | --- | --- |
| Invoice | Invoice Number, PO Number, Due Date, Subtotal, Tax Amount, Total Amount | Text identifiers, Date, Monetary amounts |
| Purchase Order | PO Number, Required Delivery Date, Subtotal, Tax Amount, Total Amount | Text identifier, Date, Monetary amounts |
| Receipt | Receipt Number, Total Amount, Payment Method | Text, Monetary, Text or Select |
| Contract | Contract Number, Effective Date, Expiry Date, Renewal Notice Days | Text, Date, Date, Integer |
| Shared where applicable | Currency, Extraction Status, Extraction URL | Text or Select, Select, URL |

Use the built-in correspondent for the supplier/sender and created date for the document's date. Preserve identifiers as text, including leading zeros. Add separate buyer, ship-to, or bill-to fields if those matter. Keep Currency separate when exporting amounts to other systems.

Paperless workflows can filter by document type on **Document Added** or **Document Updated**, attach custom fields, and add routing tags. This supports a different practical field set for each type, but does not enforce required fields. See [workflow triggers and actions](https://github.com/paperless-ngx/paperless-ngx/blob/dev/docs/usage.md#workflows).

## Paperless-GPT: OCR and structured header extraction

Use the UI at <http://localhost:3002>. Enable document type and custom field generation under Settings, and select at least one target custom field. Write modes are: **Append**, which skips every existing field even if empty; **Update**, which overwrites suggested fields while retaining other fields; and **Replace**, which replaces the whole custom field set. Choose Append for absent fields, or Update when filling fields already attached by a Paperless workflow. Avoid Replace for this design. See [GPT features](https://github.com/icereed/paperless-gpt#key-highlights).

### Connection, OCR, and persistence

The current repository's `paperless-gpt/.env` uses `LLM_PROVIDER=openai`, `VISION_LLM_PROVIDER=openai`, model `gpt-4.1-mini`, and an Azure Foundry OpenAI-compatible endpoint. These are cloud calls; the installed Ollama service does not make this configuration local. Keep the existing provider if intended, with a valid key and a deployment that accepts images for OCR.

For the README's local alternative, replace the provider settings in `paperless-gpt/.env`:

```dotenv
PAPERLESS_BASE_URL=http://paperless:8000
PAPERLESS_API_TOKEN=<Paperless API token>
LLM_PROVIDER=ollama
LLM_MODEL=llama3.2:3b
OLLAMA_HOST=http://ollama:11434
OCR_PROVIDER=llm
VISION_LLM_PROVIDER=ollama
VISION_LLM_MODEL=minicpm-v:8b
OCR_LIMIT_PAGES=0
PDF_UPLOAD=false
```

The model names match this repository's README. Pull both models in Open WebUI or with `docker compose exec ollama ollama pull <model>`. The page limit of zero requests all pages. `PDF_UPLOAD=false` keeps OCR text updates separate from uploading a new searchable PDF. See [GPT configuration](https://github.com/icereed/paperless-gpt#docker-compose).

This stack persists prompts, settings, and history under `paperless-gpt/prompts`, `paperless-gpt/config`, and `paperless-gpt/db`.
After editing environment variables or mounts, use `docker compose up -d paperless-gpt`; a plain restart does not reload Compose `env_file` changes.
Set OCR's page limit to zero for complete multipage extraction, and keep `TOKEN_LIMIT` large enough for the document rather than truncating metadata input.
Review identifiers and amounts against the scan: successful OCR does not guarantee accurate transcription.
Keep vision OCR manual until reviewed on representative scans, especially sideways pages; its output can replace better existing text.
Automatic created-date generation is disabled because poor OCR can produce invented dates or dates outside Paperless's supported range.

### Different fields for invoices and purchase orders

The existing `paperless-gpt/prompts/custom_field_prompt.tmpl` receives `{{ .DocumentType }}` and `{{ .CustomFieldsXML }}`. Keep its template variables and JSON output contract. Add these proposed rules to its instructions, or to the corresponding prompt editor:

```text
For Invoice documents, extract only Invoice Number, PO Number, Due Date,
Subtotal, Tax Amount, Total Amount, and Currency from the provided field list.
For Purchase Order documents, extract only PO Number, Required Delivery Date,
Subtotal, Tax Amount, Total Amount, and Currency from the provided field list.
For other document types, omit these fields unless explicitly applicable.
Use exact field names from the provided list. Omit missing or uncertain values.
Never infer a missing tax, total, identifier, or currency.
Dates must be YYYY-MM-DD. Monetary values must include the currency code
and two decimals, for example USD123.45.
```

The output stays an array of objects such as `{"field":"Invoice Number","value":"INV-001"}`. This is GPT's generation format, not Paperless's API payload. The [upstream prompt](https://github.com/icereed/paperless-gpt/blob/main/default_prompts/custom_field_prompt.tmpl) also omits irrelevant fields. These rules steer extraction; they are not schema enforcement.

If the installed version has **AI Workflows**, create separate Invoice and PO workflows. Give each a distinct trigger (`extract-invoice` / `extract-po`), completion tag (`extracted-invoice` / `extracted-po`), enabled steps, and its own custom-field prompt. Enable OCR within the workflow when needed so it precedes metadata. Use **Test on a document** before saving. These workflows persist beside the mounted prompts. The documented workflow options do not show a separate field-selection list per workflow; select the union in Settings and restrict each prompt to its applicable names. Workflows cannot be directly chained by using another workflow's trigger as a completion tag. See [AI Workflows](https://github.com/icereed/paperless-gpt/blob/main/docs/workflows.md).

For older images without AI Workflows, use the shared conditional prompt and manual processing first. The configured manual tag here is `paperless-gpt-manual`; automatic metadata and OCR tags are `paperless-gpt-auto` and `paperless-gpt-ocr-auto`.

## Paperless-AI: optional classification and chat

Open <http://localhost:3000> and complete setup with the Paperless URL/token, username, and provider. AI can automatically write titles, tags, correspondent, and document type, and provides semantic document chat. Its upstream README currently says the project is not maintained. See [Paperless-AI](https://github.com/clusterzx/paperless-ai).

The current `paperless-ai/.env` selects `AI_PROVIDER=custom` with a Foundry endpoint and `CUSTOM_MODEL=gpt-4.1-mini`. For local processing, select Ollama and use `OLLAMA_API_URL=http://ollama:11434` and `OLLAMA_MODEL=llama3.2:3b`. The API URL here is `PAPERLESS_API_URL=http://paperless:8000/api`.

AI's setup saves configuration to `/app/data/.env`, mounted here as `paperless-ai/data/.env`. Compose also injects `paperless-ai/.env`; conflicting values can make UI settings appear ineffective after recreation. Keep these consistent, and validate the connection in the UI. See [setup implementation](https://github.com/clusterzx/paperless-ai/blob/main/services/setupService.js) and [configuration loader](https://github.com/clusterzx/paperless-ai/blob/main/config/config.js).

### Prompt source of truth

Edit `paperless-ai/prompt.txt` for the system prompt. Compose mounts it read-only and runs `prompt-entrypoint.sh`, which exports its contents as `SYSTEM_PROMPT` before invoking the image's normal startup command. This takes precedence over the saved `SYSTEM_PROMPT` in `paperless-ai/data/.env` because the upstream dotenv loader does not override an existing environment variable. Other saved settings continue loading normally.

Apply the Compose wiring once with `docker compose up -d --force-recreate paperless-ai`. After subsequent text-file edits, run `docker compose restart paperless-ai`. Startup also synchronizes the saved prompt in `data/.env`, which the Settings page reads, so the UI reflects the file. Other saved settings are preserved. Prompt edits in the web UI can change the current session, but the text file wins again on restart. The wrapper rejects missing, empty, or whitespace-only files rather than falling back silently. The file is plain text: do not add dotenv quotes, backticks, or a `SYSTEM_PROMPT=` prefix.

The file requests English-only metadata and existing English tags.
Paperless-AI still appends its built-in JSON/language instructions; leave `USE_PROMPT_TAGS` disabled to avoid its separate built-in prompt path.
The mounted `restriction-prompt-service.cjs` accepts both tag names and tag objects, preserving the allowed-tag list passed by scan and manual routes.
The startup wrapper also runs `patch-dashboard.cjs` to guard chart/modal initialization on pages without those elements, fixing JavaScript exceptions on Manual.
This compatibility patch is idempotent and fails explicitly if the expected upstream initialization code changes.
Run both regression suites: `node --test .\paperless-ai\restriction-prompt-service.test.cjs .\paperless-ai\patch-dashboard.test.cjs`.

### Custom fields are supported, with limitations

AI's source confirms that `ACTIVATE_CUSTOM_FIELDS` enables field writes. Returned `field_name` values are matched to **existing** Paperless fields; suggested values replace those fields while unrelated existing fields are retained. Pre-create the fields. This is implemented in [buildUpdateData](https://github.com/clusterzx/paperless-ai/blob/main/server.js).

For the current custom provider, the `CUSTOM_FIELDS` setting is a global list used to build the extraction prompt. Example:

```dotenv
ACTIVATE_CUSTOM_FIELDS=yes
CUSTOM_FIELDS={"custom_fields":[{"value":"Invoice Number"},{"value":"PO Number"},{"value":"Due Date"}]}
```

Set the list through the UI where available, and include document-type conditions in `SYSTEM_PROMPT`, such as filling Invoice Number only for invoices. Missing values should be omitted. This supports conditional extraction rather than separate enforced schemas. See [custom provider implementation](https://github.com/clusterzx/paperless-ai/blob/main/services/customService.js).

AI's built-in output instructions ask for bare numbers for money, whereas GPT's Monetary instructions include a currency code. Validate monetary compatibility against the installed Paperless version before using AI for financial fields. GPT is the proposed owner of these fields in this stack. See [AI output instructions](https://github.com/clusterzx/paperless-ai/blob/main/config/config.js).

## Proposed processing order

Compose disables Paperless-AI's automatic processing so GPT is the sole automatic metadata writer; AI remains available for manual analysis and chat.
Both tag prompts reject non-English and processing-control tags.
Queue unverified imports with `paperless-gpt-manual` for review in GPT; `paperless-gpt-auto` applies suggestions without review.
The routing below is a proposed refinement; automatic modes write results, so review their output.

```mermaid
flowchart TD
    A[Upload to Paperless-ngx] --> B[Initial text extraction]
    B --> C[GPT OCR if needed]
    C --> D[Classify or review document type]
    D --> E[Route to Invoice or PO extraction]
    E --> F[Review custom header fields]
    F --> G[Optional separate line-item extractor]
```

Proposed Paperless routing rules:

| Trigger | Filters | Assignment |
| --- | --- | --- |
| Document Added | Needs improved OCR | Add `paperless-gpt-ocr-auto` |
| Document Updated | OCR-complete tag; extraction not completed or queued | Queue classification or manual review |
| Document Added or Updated | Type Invoice; text ready; neither `extract-invoice` nor `extracted-invoice` | Add `extract-invoice` |
| Document Added or Updated | Type Purchase Order; text ready; neither `extract-po` nor `extracted-po` | Add `extract-po` |

These are proposed rules, not installed workflows. For documents with good embedded text, skip the OCR gate. For scanned documents, require the configured `paperless-gpt-ocr-complete` tag before routing. Do not queue OCR and an independent metadata writer simultaneously. If type is unknown, classify/review first; an upload-only type filter will miss types assigned later. Include completion and queue exclusions to prevent repeated updates from rerunning extraction.

Do not pre-attach empty fields when using GPT Append. If Paperless attaches the type's fields as blanks, choose Update and review its overwrite behavior.

## Child line items: what requires additional work

There is no documented native repeating group containing description, quantity, unit price, and line total in this stack. Paperless custom fields are document-level values with one occurrence per field; neither integration documents a child-item store. OCR can preserve table text, and a model can suggest rows, but that does not provide editable, typed, queryable item records. A Document Link can connect an invoice to a PO, not create the PO's line items. See the [Paperless field model](https://github.com/paperless-ngx/paperless-ngx/blob/dev/docs/usage.md#custom-fields).

Two proposed approaches:

| Approach | Setup | Tradeoff |
| --- | --- | --- |
| Lightweight text payload | Create a Text field `Line Items JSON`; ask GPT to fill it with serialized JSON and manually validate it | No native row editor, item schema, arithmetic validation, or numeric item filtering; not verified end to end |
| Structured records | Add a separate extraction worker and datastore keyed by Paperless document ID | Requires development or an additional integration; supports real child rows and reporting |

For the lightweight option, keep GPT's outer array contract: the `value` is a **string** containing serialized JSON, not a nested custom-field array. Example only:

```json
[
  {
    "field": "Line Items JSON",
    "value": "[{\"line_number\":1,\"description\":\"Widget\",\"quantity\":2,\"unit_price\":12.50,\"line_total\":25.00,\"currency\":\"USD\"}]"
  }
]
```

A proposed external store should contain a document header and a child table with `paperless_document_id`, `line_number`, `sku`, `description`, `quantity`, `unit`, `unit_price`, `discount`, `tax`, `line_total`, and `currency`. Use decimal arithmetic and allow fractional quantities and unit prices with more than two decimals. Preserve source page/text and review status.

Suggested integration sequence:

1. After OCR and classification, queue the document ID to a worker. Use a guarded Paperless Document Updated webhook or polling of a dedicated extraction tag.
2. Fetch content from `GET /api/documents/{id}/`; fetch the original if visual table extraction is needed.
3. Request a type-specific JSON schema containing header fields and a `line_items` array. Omit uncertain values and retain evidence for review.
4. Validate types, row counts, currencies, discounts, and totals with rounding tolerance. Account for shipping and other header charges rather than assuming the sum of rows equals the invoice total.
5. Upsert by document ID and content/version hash so retries do not duplicate items. Require review on mismatches.
6. Write selected header values and an Extraction URL/status back through `PATCH /api/documents/{id}/`. Read and merge existing custom fields before writing so unrelated values survive.

Paperless exposes document and custom-field APIs; inspect the running instance's schema at <http://localhost:8000/api/schema/view/>. See [API documentation](https://github.com/paperless-ngx/paperless-ngx/blob/dev/docs/api.md). The worker and child datastore above are a proposed extension and are not included in this repository.

## Acceptance checks before enabling automation

Use a small sample containing a multi-page invoice, a PO, a receipt, and an ambiguous scan. Confirm:

- Document type is correct, including when assigned after ingestion.
- OCR includes every page and retains table rows and identifiers.
- Invoice and PO documents receive only their applicable fields.
- Missing values remain missing; dates, currencies, decimals, and leading zeros survive.
- Existing reviewed values behave as expected under the selected write mode.
- Completion tags prevent repeated processing, and failed jobs are visible for review.
- Settings and prompts survive container recreation after persistence is configured.
- Any proposed line-item output includes every row and reconciles with the source.

## Demo verification (2026-11-16)

Tested Paperless-ngx 3.3.0, Paperless-GPT 0.29.0, and Paperless-AI 3.0.9 using the configured Foundry model.
This is a reviewed-extraction demo, not unattended accounts-payable automation.

| Check | Result |
| --- | --- |
| Dataset integrity | All 34 originals match the source-file checksums; every thumbnail and original download works. |
| Language | 68 fresh analyses across both AI services returned no German tags; this is observed behavior, not an output-language guarantee. |
| Browser workflows | 21 checks passed, covering login, PO search, preview/download, upload, save/discard, GPT review/apply, leading zeros, excluded fields, history, settings, and duplicate rejection. |
| Extraction regressions | A 12-document GPT rerun preserved eight known PO identifiers, omitted single-value fields for both invoice bundles, and avoided Purchase Order tags on the tested non-PO documents after stale tags were removed. |
| Invoice summary | Ad-hoc Analysis correctly summarized an invoice while excluding its packing list, without updating either document. |
| OCR | Playground processed 1-, 2-, and 8-page scans without overwriting stored text; sideways scans still misread names/amounts, and one dense page hit the output limit. |

Duplicate rejection is enabled with `PAPERLESS_CONSUMER_DELETE_DUPLICATES=true` in `paperless/.env`.
The incoming duplicate copy is discarded, not the existing document; documents in Trash also count as duplicates.
Restore an existing document rather than re-uploading it.

### Suggested demo flow

1. Open [Paperless](http://localhost:8000), search by supplier or PO, and compare the scan with its searchable text and PO Number.
   The packing list at [document 4](http://localhost:8000/documents/4/details) is a reviewed example.
2. In [GPT Home](http://localhost:3002), clear the initial selection, select only the intended example, and **turn off Created date** before generating suggestions.
   The manual UI initially enables that option even though automatic date generation is disabled.
   Review each field before Apply; applying consumes the manual-review tag.
3. In [Ad-hoc Analysis](http://localhost:3002/adhoc-analysis), select the invoice at document 10 and packing list at document 4, then run the default invoice-summary prompt.
   The result is a temporary report, not a saved set of invoice fields.

GPT Home and Ad-hoc Analysis currently show only the first 25 queued documents; Paperless search and the OCR document picker can access all 34.
Only PO Number is configured as a persistent extracted custom field; invoice number, totals, and native repeating line items are not configured.
GPT preserves existing tags, so correcting its prompt does not remove previously incorrect tags.
Paperless-AI can still suggest tags outside the allowed list and misclassify poor OCR; keep it optional for the demo.
For OCR and date precautions, follow [Connection, OCR, and persistence](#connection-ocr-and-persistence); do not apply unreviewed OCR or use the mixed-invoice bundles as single transactions.

## POC Phase 1 baseline (2026-11-26)

**Status: Blocked; Phase 2 must not start.**
This section records fresh read-only observations, executable fixture assets, and proposed contracts, not an implemented processing application.
The pre-existing changes to `POC-Implementation-Plan.md` were preserved.
No services were restarted/reconfigured, documents uploaded/deleted/reimported, prompts changed, credentials printed, or changes staged/committed.
Historical verification above remains historical.

### Fresh inventory and protected evidence

| P1-T01 observation | Fresh result and limitation |
| --- | --- |
| Repository/root | `git rev-parse --show-toplevel` resolved `C:\git\paperless-stack`; initial status had only the implementation plan modified |
| Runtime | Python 3.11.9; Docker client/server 29.8.2; all ten existing Compose services running |
| Image versions | Paperless image label 3.3.0, Paperless-AI 3.0.9, Gotenberg 8.25.1, Tika 4.1.0, Dozzle v11.3.1; image IDs recorded for every service |
| Unverified version strings | Local Compose uses mutable tags; GPT's historical 0.29.0 is not a fresh binary-version assertion; Ollama label `24.04` is not an Ollama software version; PostgreSQL/Redis image tags are 18/8 |
| Library lookup | Authenticated `GET /api/documents/?page_size=100&full_perms=true` returned all 34 records, including owner and explicit `view`/`change` permissions |
| Original integrity | One actual ID was looked up and downloaded with `original=true`; its 201,401-byte, two-page PDF SHA-256 exactly matched an existing local original; other 33 originals were not freshly downloaded/hash-verified |
| Metadata | Eight current document types, twelve correspondents, twelve tags, one string custom field named PO Number; identifiers/values and permission mappings remain in protected evidence |
| Legacy type mapping | Existing types include Packing Slip and Pick List / Receiving Document; canonical Overstock Sheet is absent; no type provisioning or alias migration performed |
| Tasks | `GET /api/tasks/?page_size=100` reported 509 tasks; inspected first 100 statuses were success; actual `GET /api/tasks/{id}/` matched its list ID; remaining history and fault/retry behavior unverified |
| API/download | List, detail, metadata, schema and original download returned 200; nonexistent document returned 404; anonymous list and original download returned 401 |
| Access limits | Four records have an owner; all 34 returned explicit permissions with `full_perms=true`; no separately approved viewer/restricted-user credentials were available, so cross-user denial is not proven |
| Queue ownership | GPT manual queue 34; GPT automatic metadata, automatic OCR and OCR-complete queues each 0; live AI `DISABLE_AUTOMATIC_PROCESSING=yes`; GPT automatic tag handlers remain configured |
| GPT persistence | Custom extraction enabled for field ID 1 in update mode; automatic created date false and PDF upload false; no assistant configuration changed |
| Deployment | Root Compose is the existing shared local stack; `deploy\azure\compose.yaml` is the separate pinned staging template, not evidence of a freshly deployed isolated application target |

The installed OpenAPI document reported `info.version` `6.0.0 (10)`, which is an API/schema version rather than a replacement for the image's 3.3.0 label.
Supported repository operations were inspected, including `GET /api/tasks/{id}/`, `GET /api/documents/{id}/download/`, `POST /api/documents/post_document/`, and `PATCH /api/documents/{id}/`.
Only GET repository operations were invoked.
Task submission, timeout reconciliation, duplicate/trash handling, and permission enforcement for a separate user remain future isolated integration checks.
The current broad integration token is not an application-user authorization policy.
Empty automatic queues are not proof automatic handlers are disabled.
Application ownership must explicitly disable competing GPT automation during Phase 4 integration, not during this read-only baseline.

Protected local evidence is in `phase1\.local\repository.json`, `phase1\.local\connectivity-first.json`, `phase1\.local\connectivity.json`, and the downloaded `original-<id>.pdf` named inside `repository.json`.
The directory is gitignored and its Windows ACL was restricted to the executing user and SYSTEM before writing evidence.
The inventory includes private metadata, object IDs, original hashes/paths, permissions, task references, image IDs, and safe setting snapshots; do not publish it.
The probe never saves credentials or raw private OCR content, and never sends repository bytes or metadata to the model.
`phase1\.local\synthetic-b-page3.png` is an agent-inspected rendering of the public synthetic rotated page, not owner sign-off.

### Fixture assets and execution

`phase1\manifest.schema.json` defines version 1 of the fixture evidence envelope.
`phase1\fixture_manifest.py` adds semantic checks for source hashes, actual PDF page counts, exact page dispositions/group coverage, required type-specific header sets, evidence bounds, unavailable reasons, complete expected row counts, decimal strings, unique PO references, review issues, and all seventeen section 9 gate entries.
`--require-approved` additionally rejects unsigned sources and unapproved coverage entries; validation cannot authenticate a signer's authority or replace a human comparison.
Owner-reviewed synthetic sources may support a generic demonstration, but their `provenance` must stay `synthetic` and must never be described as client-verified.
Put authorized private fixture PDFs, adapted manifests and signed comparison evidence inside the protected directory, not the public fixture directory.
Source paths must remain relative to and inside their manifest directory.
Expected headers use `{value,pages,anchor,confidence,unavailable_reason}`, with unavailable values represented by null and a reason, and confidence unavailable rather than fabricated.
PO values are arrays of text identifiers; row cells retain decimal strings and all optional absent cells as null.

| Public source | Authored ground truth and limitation |
| --- | --- |
| `phase1\fixtures\supplier-a.pdf` | Ten pages, eight groups: first PO pages 1–3 including continuation/terms; second PO page 4; invoices pages 5/6; one shared BOL page 7; packing page 8; pick page 9; synthetic Overstock page 10 |
| Supplier A BOL | Exactly one group linked to synthetic `000123-A` and `000124-A`; these are invented regression identifiers, not acceptance claims about the existing library |
| `phase1\fixtures\supplier-b.pdf` | Four pages, three groups; customer PO `00B-007-Z`, supplier order `SALES-9999` and delivery `DELIVERY-8888` are distinct; complete 30-row invoice across pages 2/3, with page 3 rasterized and sideways |
| `phase1\fixtures\exceptions.pdf` | Nine pages: missing PO, `IN BODY`, missing date, self-organization, unknown type, conflicting PO/arithmetic, simulated uncertain mark, blank page and unconfirmed boundary page |
| `phase1\fixtures\pick-original.pdf` / `pick-annotated.pdf` | Separate byte hashes for an authored annotation variant; no inferred receiving quantities; exact reupload scenario reuses unchanged original bytes |
| `phase1\fixtures\manifest.json` | Five sources, 25 pages, 20 groups, 38 complete authored PO/invoice rows; all six types; seventeen-gate coverage matrix distinguishes synthetic assets from blocked future integration scenarios |

`phase1\build_synthetic_fixtures.py` is the public fixture authoring source and produces both PDFs and expectations.
Consequently PDF/manifest agreement is a generator regression, **not independent extraction accuracy or owner-reviewed ground truth**.
The cases include fractional quantity, four-decimal unit price, percentage discount, repeated table headers, explicit currency, continuation, a Packing Slip input heading, blank page, annotation variants and arithmetic mismatch.
Real difficult scans, genuine handwriting, an independently reviewed second layout, and approved existing-library-to-fixture mappings remain unavailable.
The two-page live download establishes access/integrity only; its business values were not approved as an acceptance oracle.
The current corpus has twenty logical documents, not the more-than-25-document search acceptance set.
Malformed/encrypted source rejection, formula-leading export values, multi-user permissions and recovery scenarios are matrix entries requiring later executable integration evidence, not claimed PDF test coverage.

Run from PowerShell in the repository root:

```powershell
python .\phase1\build_synthetic_fixtures.py
python .\phase1\fixture_manifest.py .\phase1\fixtures\manifest.json
python -m unittest discover -s .\phase1\tests -v
python .\phase1\fixture_manifest.py .\phase1\fixtures\manifest.json --require-approved
```

The builder overwrites only its five public synthetic PDFs and manifest; never point it at private evidence.
The first three commands pass; the fourth intentionally exits 1 until actual source/coverage approvals are supplied.
Final verification passed all fifteen focused tests, reproduced byte-identical PDFs/manifest on a second build, and passed `git diff --check`.
The focused test suite exercises dropped/duplicated pages, bad hashes, missing rows, float/nonfinite decimals, missing evidence, invented receiving, absent approval evidence, duplicate PO links, escaped paths, and incomplete coverage/review issues.
Existing installed dependencies were used without installation.
`phase1\requirements.txt` records the observed validation-tool versions, not an application-runtime decision.
Only if a documented command reports missing packages, restore these test dependencies with `python -m pip install -r .\phase1\requirements.txt`.

### Actual integration probes (P1-T04)

The current implementation request explicitly permitted initial non-sensitive synthetic prompts against the already configured model endpoint.
That permission does **not** approve sending document contents, personal data or the private fixture manifest to a cloud endpoint.
The endpoint is the existing `paperless-gpt\.env` HTTPS OpenAI-compatible configuration; secrets remain server-side and are never command-line arguments.
The script refuses redirects, bounds response size, uses finite timeouts, performs no automatic retries, and prints only status categories and evidence locations.
Repository calls are fixed to the README-authorized `http://localhost:8000`; changing a deployment target requires an explicit reviewed probe change.

Before the first probe, create a private output directory from PowerShell:

```powershell
New-Item -ItemType Directory -Path .\phase1\.local -Force | Out-Null
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
icacls .\phase1\.local /inheritance:r /grant:r "${identity}:(OI)(CI)F" 'SYSTEM:(OI)(CI)F'
python .\phase1\integration_probe.py --help
python .\phase1\integration_probe.py --repository
python .\phase1\integration_probe.py --allow-synthetic-model
```

Proceed only if the ACL command succeeds.
The repository command writes `repository.json` and the single downloaded original; the model command writes `connectivity.json`, so retain an evidence copy before deliberately repeating it.
The initial combined invocation `python .\phase1\integration_probe.py --repository --allow-synthetic-model` exited 1; its report was preserved as `connectivity-first.json`.
The repository-only invocation then passed, including full permissions and the actual task/detail/original checks.
Both synthetic text calls returned HTTP 200, model `gpt-4.1-mini-2025-04-14`, `finish_reason=stop`, and exact `POC_OK`.
Both initial version-1 synthetic image calls returned HTTP 200 with the same model, but failed the 64-pixel red-square semantic check.
The diagnostic repetition preserved the synthetic response `Blue` for the red square.
Image transport alone was insufficient evidence; the bounded follow-up below establishes limited actual interpretation while retaining the failed cases.
No extraction-quality success is claimed and neither the original failures nor the remaining diagnostic failure is waived.

#### Bounded synthetic vision follow-up

`python .\phase1\vision_diagnostic.py` sends exactly four distinct diagnostic cases to the existing configured endpoint, with no retries or configuration changes.
`python .\phase1\vision_diagnostic.py --help` performs no model requests.
The GPT and AI endpoint settings match, both configured providers are OpenAI-compatible, and the path is the existing Azure Foundry `/openai/v1/` route.
Neither environment nor urllib's effective system proxy lookup reported configured proxies.
The generated RGB PNG/JPEG images were decoded locally, and the quadrant/digit sources were additionally visually inspected.
The quadrant source is genuinely red/green/blue/yellow and the digit source genuinely reads `7319`.
The base64 data URI and Chat Completions `image_url` shape are valid; requests explicitly use `detail=high`.

| Diagnostic case | Actual result with `gpt-4.1-mini-2025-04-14` |
| --- | --- |
| 512×512 red central square, white border, PNG | HTTP 200, `Red`, stop; correct; 436 prompt tokens |
| 512×512 four-color quadrants, PNG | HTTP 200, `green, lime, blue, yellow`, stop; incorrect top-left red; 449 prompt tokens |
| 512×256 black printed digits, PNG | HTTP 200, exact `7319`, stop; correct; 226 prompt tokens |
| Same large red square as JPEG | HTTP 200, `Red`, stop; correct; 436 prompt tokens |

The diagnostic exits 1 because the quadrant case fails.
Correct transcription and correctly interpreted PNG/JPEG controls demonstrate the endpoint does not simply ignore every image and that PNG encoding is not generally broken.
The original tiny, unbordered, automatic-detail square was an inadequate standalone capability discriminator; changing size, border and detail produced a correct result, but this does not isolate the model's internal failure mechanism.
Version 2 of the connectivity probe now uses the verified larger bordered red stimulus, records its hash/version/dimensions, and successfully passed both text and vision checks on an actual follow-up call.
This repairs probe robustness rather than asserting general vision accuracy.
The remaining quadrant misidentification is an observed inference/preprocessing limitation of this request/deployment combination, not proof that vision is unsupported or that an external proxy modified the request.
No justified live provider configuration change was identified.
Recommended next action is endpoint-owner investigation using these preserved synthetic bytes, followed by approved representative document evaluation before selecting or changing a deployment; do not enable automatic OCR/extraction on the strength of connectivity alone.
Document data-flow approval and independently reviewed fixtures remain blockers.
The quadrant failure remains a diagnostic limitation to investigate during representative evaluation, not an additional Phase 1 exit criterion.

Protected diagnostic evidence is `phase1\.local\vision-diagnostic.json` and its `vision-*.png`/`vision-*.jpg` inputs.
The initial diagnostic repetition was preserved as `phase1\.local\connectivity-v1.json`; `connectivity.json` now records the successful version-2 connectivity check.
The revised repository verdict requires every metadata endpoint, complete document/permission inventory, required schema operations, all control-queue outcomes, matched detail/task IDs, original byte/hash evidence, and anonymous denials.
A failed/missing queue or metadata response, missing permissions, partial inventory or absent task-detail check now fails rather than being skipped.
Six additional evaluator tests demonstrate that missing evidence, HTTP-only success, incorrect model content, missing returned model identity, and truncated output cannot produce functional success.
The synthetic evaluator records in those unit tests are not live-integration evidence.
Actual `--repository` and corrected `--allow-synthetic-model` commands both exited 0 after these changes.

### Decision record (P1-T05)

No named approval for the following foundational choices was found in repository documentation or the available recent local decision history.
The existing stack/provider and generic staging template establish historical configuration, not business-rule or new-application authorization.
The recommendations below are reversible discussion proposals; none is an implementation default or an owner decision.
Each approval must record approver/role, date, scope and a protected evidence reference before P1-T06 sign-off.

| Decision | Recommendation for review | Exact missing approval/input |
| --- | --- | --- |
| Runtime/framework | One Python/Django API+worker codebase, PostgreSQL, server-served UI with PDF.js; keep decimal arithmetic server-side | Supported Python/framework versions and UI/dependency policy |
| Identity/roles | Reuse explicit Paperless user identities through a server-side session adapter; intersect app operator/viewer role with current Paperless view/change grants, never service-token breadth | Approved authentication flow, user/group mapping, who may correct/publish, approved viewer and restricted-user test accounts |
| PO identity | Preserve text, leading zeros, letters and suffixes; make namespace explicit and perform only approved whitespace/dash substitutions | Global versus organization/vendor namespace, valid identifier formats, alias/case/whitespace/dash rules |
| Vendor ownership | Application owns canonical vendor/alias records; map reviewed supplier to repository correspondent | Canonical vendor steward, approved aliases and explicit deploying-organization exclusion list |
| Money/quantity | Decimal strings on wire, PostgreSQL NUMERIC/Python Decimal, explicit currency or null, distinct percent/amount discount, no inferred USD | Supported currencies, rounding/total tolerance, charge treatment and permitted precision/range |
| Intake | Configurable byte/page limits and explicit malformed/encrypted/blank outcomes; do not invent a production batch limit | Representative authorized batch sizes and owner-approved file/page limits |
| Deployment/backup | Develop on an isolated local target first; extend existing Azure template only after foundation acceptance | Named target/namespace, transport/access/storage constraints, separate app DB credentials, backup owner and isolated restore target |
| Cloud data flow | Existing provider may receive only the presently authorized synthetic connectivity payloads | Named authorization describing permitted document classes, endpoint/deployment, region/retention constraints and evaluation fixtures |
| Missing-required exception | No exception: documents remain Needs review unless owner explicitly approves an audited exception policy | A policy is optional; absence must not be treated as permission to publish incomplete documents |

### Proposed artifact and operation contracts (P1-T06, unsigned)

These are concrete review candidates so the next agent does not invent an unrelated architecture.
They are **not approved contracts**, and P1-T06 cannot complete while P1-T03/T04/T05 are blocked.
No paths under `app\` listed below have been scaffolded.

| Logical artifact family | Proposed repository paths |
| --- | --- |
| Scaffold, config, migrations, access | `app\manage.py`, `app\poc\settings.py`, `app\documents\models.py`, `app\documents\migrations\`, `app\documents\access.py` |
| Repository adapter, storage, jobs/outbox | `app\documents\paperless.py`, `app\documents\source_store.py`, `app\documents\jobs.py`, `app\documents\outbox.py`, `app\documents\management\commands\worker.py` |
| Intake, page analysis, grouping, derived PDF | `app\documents\intake.py`, `app\documents\pages.py`, `app\documents\grouping.py`, `app\documents\derived_pdf.py` |
| Schemas, extraction, normalization, links, rows | `app\documents\schemas\`, `app\documents\extraction.py`, `app\documents\normalization.py`, `app\documents\po_links.py`, `app\documents\rows.py` |
| Corrections, comparisons, issues, publication | `app\documents\corrections.py`, `app\documents\comparisons.py`, `app\documents\review.py` |
| API/query/export | `app\documents\urls.py`, `app\documents\api.py`, `app\documents\search.py`, `app\documents\export.py` |
| Upload, PDF/review, search UI | `app\documents\templates\documents\`, `app\documents\static\documents\` |
| Backfill/operations/deployment | `app\documents\management\commands\backfill.py`, existing `deploy\azure\compose.yaml`, `backup.sh`, `restore.sh`; local application wiring in root `compose.yaml` |
| Tests and evaluation | `app\documents\tests\`, `app\tests\browser\`; reuse `phase1\fixtures\manifest.json` and protected independently reviewed manifests, not a second fixture oracle |

#### Record and value envelope

Use opaque UUIDs for batches, uploads, source objects, logical documents, grouping revisions, extraction runs, rows, issues, jobs, comparisons and audit events.
Repository IDs stay separate integers; neither PO/type nor invoice number identifies a document.
Every API-visible logical document carries integer `revision`, `grouping_revision_id`, `processing_state` and independent `sync_state`.
Business states are exactly Received, Processing, Needs review, Indexed and Failed; sync states are pending, synchronized and failed.
Permission scope and ownership are stored on each source/document and rechecked at request execution and job completion.

| Record | Proposed authoritative contents and invariants |
| --- | --- |
| Batch/upload/source | Actor/time/upload outcome, access scope, immutable storage key, SHA-256, original filename, byte/page counts; exact reupload creates a new upload event with an access-scoped source reference |
| Group/document | Stable document UUID, source UUID, ordered page list, grouping revision, active/superseded flag, repository ID, type, business/sync states, revision; all pages mapped once or explicitly disposed |
| Run | Source/grouping hash, schema/extractor/prompt versions, requested deployment and returned model, protected immutable raw result, covered pages, timestamps and outcome; never update reviewed values in place |
| Field/row | Immutable raw/normalized candidate, separate reviewed value/origin/actor, ordered stable row ID, printed line number distinct from row ID, evidence pages/optional reliable boxes, confidence or unavailable |
| Vendor/PO | Canonical vendor plus approved aliases/exclusions; namespace/raw PO/normalized key; unique active `(document_id,namespace,key)` link; provisional/reviewed provenance; no cross-upload merge on shared PO |
| Issue/comparison | Target document/field/row/page, reason, blocking flag, resolution actor/time, originating run; comparison references base document revision and explicit reviewer row correspondence |
| Job/outbox/audit | Unique operation key, attempt/lease fencing token/expiry/retry time/task ID, terminal error; audit actor/action/time/before/after/run; projection outbox includes target revision |

Persist dates as source dates independently of repository created/upload timestamps.
Persist quantities/prices/amounts as NUMERIC without binary floats, but approve precision/range/rounding rules before migrations.
The wire value envelope is `{raw,normalized,reviewed,origin,evidence:{pages,anchor,boxes},confidence,unavailable_reason}`.
Decimal values are JSON strings; identifiers remain text; unavailable values and currency remain null, not zero, empty placeholders or inferred values.
Boxes are null when unreliable and page references remain required for supported values.
Structured rows include the Phase 1 cell names, ordered pages and evidence; `received_quantity` is reserved and stays null without confirmed receiving evidence.
Use six versioned schema files named `purchase-order.v1.json`, `invoice.v1.json`, `packing-list.v1.json`, `bill-of-lading.v1.json`, `pick-list.v1.json`, and `overstock-sheet.v1.json`.
Their shared required headers are PO_NUMBER/DOC_TYPE/VENDOR_NAME/DOC_DATE; additional headers follow section 2 exactly, and only PO/invoice responses contain structured rows.
Unknown type is null with a blocking issue; Packing Slip is input-only alias; response schema validation and complete page coverage precede candidate persistence.

#### Proposed HTTP contract

All routes below are relative to `/api/v1`; they require an authenticated server-side session except login and minimal liveness.
The authentication exchange route and credential retention/encryption mechanism remain subject to the identity decision and are intentionally not implemented.
Every mutation requires CSRF protection, an operator role, current access to all affected sources/documents, and an `Idempotency-Key` scoped to actor and operation.
Revision mutations require `If-Match: "<revision>"`; the request body contains no duplicate revision authority.
For a revisioned success, return `{data:<operation result>,revision:<new integer>,sync_state:"pending"}` and the new ETag.
Asynchronous intake returns 202, creation returns 201 where specified below, and other successful mutations return 200.
Read collections return `{items,next_cursor,total}` after authorization filtering, with stable `(created_at,id)` ordering and an opaque snapshot-bound cursor.
Safe errors are `{error:{code,message,request_id,details}}`; 401 unauthenticated, 403 role denial, 404 inaccessible/absent user-visible object, 409 revision/idempotency conflict, 413 limit, 422 invalid input/unresolved gate, 503 dependency unavailable.
A revision conflict exposes current revision only after access is verified; error details never contain credentials, OCR or restricted object identifiers.
The internal Paperless adapter preserves actual 403 versus 404 for diagnostics while user routes conceal inaccessible object existence.

| Method and route | Exact request intent | Successful data / transaction boundary |
| --- | --- | --- |
| `POST /batches` | JSON `{}` | 201 `{batch_id,created_at}`; atomically batch plus audit |
| `POST /batches/{batch}/uploads` | Multipart `files[]`; server enforces approved byte/page limits | 202 `{uploads:[{upload_id,source_id,outcome,job_id,error}]}`; source bytes hash-verified before each per-file source/upload/audit/job transaction |
| `GET /batches/{batch}` | No body | `{batch_id,source_count,logical_count,uploads,documents}` with per-file outcomes and per-stage state; authorized counts only |
| `GET /sources/{source}/original` | No body; authorized byte/range request | Immutable `application/pdf` bytes, correct content length/range and hash ETag; no public share URL |
| `GET /documents/{doc}` | No body | `{id,revision,grouping_revision_id,type,headers,rows,po_links,issues,processing_state,sync_state,evidence}` |
| `GET /documents/{doc}/pdf` and `/pages/{page}/thumbnail` | No body | Authorized current derived PDF/image; superseded evidence requires explicit authorized revision selection |
| `GET /sources/{source}/groupings` | No body | Current and historical `{grouping_revision_id,revision,groups,dispositions,issues}` |
| `POST /sources/{source}/groupings` | `{groups:[{document_id,pages}],dispositions:[{page,reason}],action:"confirm" or "revise"}`; complete resulting ordered mapping | `{grouping_revision_id,documents,invalidated_document_ids}`; mapping/supersession/active link retirement/search removal/audit/outbox atomic |
| `PATCH /documents/{doc}/headers` | `{values:{field:typed_value},reason}` | Current headers/issues; canonical values, PO links if affected, local indexes, revision, audit and outbox atomic |
| `PUT /documents/{doc}/po-links` | `{links:[{raw,namespace,origin}],reason}`; complete replacement set | Reviewed/provisional normalized links and issues; same correction transaction; unauthorized namespace or unapproved normalization rejects |
| `POST /documents/{doc}/type-reruns` | `{doc_type,reason}` | 202 `{run_id,comparison_id,job_id}`; archive incompatible candidates, revalidate, audit and queue without replacing reviewed values |
| `PUT /documents/{doc}/rows` | `{action:"add/change/delete/split/merge",rows:[{id,source_row_ids,order,pages,cells}],reason}`; full explicit resulting set | Rows/issues; no guessed allocation; rows/product index/revision/audit/outbox atomic; new rows use server UUIDs |
| `POST /documents/{doc}/reruns` | `{scope:"headers" or "rows" or "all"}` | 202 `{run_id,comparison_id,job_id}`; immutable candidate run only, reviewed data untouched |
| `GET /documents/{doc}/comparisons/{comparison}` | No body | `{base_revision,prior,proposed,ambiguous_rows,required_choices}`; protected candidate evidence |
| `POST /documents/{doc}/comparisons/{comparison}/accept` | `{field_choices,row_correspondence,resulting_rows,reason}` | Reviewed result/issues; stale base revision or unresolved correspondence returns 409/422; correction transaction atomic |
| `POST /documents/{doc}/issues/{issue}/resolve` | `{resolution,reason}` | Issue/document state; server revalidates underlying requirement rather than allowing a note to bypass it; atomic issue/revision/audit/outbox |
| `POST /documents/{doc}/publish` | `{}` | Indexed only with current grouping, reviewed required fields and complete acceptable PO/invoice rows, no blocking issues; atomic eligibility/state/revision/audit/outbox |
| `GET /documents/{doc}/history` | `cursor`, `limit` | Authorized immutable events and revision references; no restricted linked documents |
| `GET /review` | `issue`, `type`, `state`, `cursor`, `limit` | Authorized review queue with explicit issue targets and sync state |
| `GET /search` | `po`, `namespace`, `mode=exact|partial`, `vendor`, `type`, `date_from/to`, `amount_min/max`, `doc_id`, `bol`, `shipment`, `product`, `include_pending`, `cursor`, `limit` | One result per active authorized document plus matching direct links; inclusive date/amount bounds, exact relation equality distinct from partial mode |
| `GET /documents/{doc}/related` | `cursor`, `limit` | Deduplicated authorized documents sharing direct active PO links only; matching namespace/key/provisional state shown |
| `POST /exports` | `{filters:<search filters>,format:"json" or "csv"}` | Authorized streamed attachment with headers/links/rows/issues/status/source IDs; exact decimal/text serialization and spreadsheet-safe formula handling |
| `POST /jobs/{job}/retry` | `{reason}` | 202 `{job_id,state}`; deliberate bounded retry audited only after actor/access/current revision check |
| `GET /health/live` and `/health/ready` | No body | Minimal liveness; readiness 200/503 without internal secrets; detailed dependency status restricted to operators |

The page map operation represents split/merge/reorder by the complete resulting mapping rather than loosely specified incremental edits.
No grouping operation may silently omit or duplicate a document page; blank/unreadable/review disposition changes are explicit.
Projection failure never rolls back a committed local correction or reports synchronized success.
Structured search filters require existing indexed fields; optional PRO/sales-order filters are added only when their fields are actually persisted.

#### Worker and failure contract

| Worker operation | Input, stable key and durable effect |
| --- | --- |
| `analyze-source` | `{source_id,source_hash,analyzer_version}`; key includes access scope/source/hash/version; immutable page evidence and accountable disposition |
| `propose-grouping` | `{source_id,analysis_id,grouping_version}`; key source/analysis/version; uncertain proposal remains review |
| `derive-group` | `{document_id,grouping_revision_id,grouping_hash}`; key document/grouping/derive-version; hash-verified immutable derived PDF |
| `ingest-repository` | `{document_id,grouping_revision_id,derived_hash}`; stable key current document/grouping/ingest-version; persist task ID and reconcile before any resubmission |
| `extract-headers` / `extract-rows` | `{document_id,grouping_revision_id,run_id,schema_version,prompt_version,extractor_version,model}`; key run/stage; immutable validated candidates only |
| `project-document` / `retire-projection` | `{document_id,revision,grouping_revision_id}`; key document/revision/action; apply only current authorized revision; mark sync pending/synchronized/failed |

Claim jobs with an exclusive renewable lease and incrementing fencing token; all completion writes require the matching unexpired lease and current grouping/document revision.
Model and repository network calls occur outside database transactions.
Commit canonical changes, local search/link updates, audit and outbox together; rollbacks leave none of these partially visible.
External side effects are at-least-once and reconciled, not falsely described as an exactly-once cross-system transaction.
Persist submission intent before repository calls, then repository task identity/outcome; a lost response must be reconciled against task/document evidence before retry.
Bound retries and backoff in approved operational configuration, preserve terminal failures, and distinguish permission revocation, invalid schema, timeout, truncated response, duplicate and trash outcomes.
Grouping supersession retires affected active links/search eligibility and invalidates candidates in the same transaction, then fences stale jobs and schedules visible projection retirement.
Rerun row matching is never guessed across edited boundaries.

The proposed walkthroughs are: fresh upload preserves bytes before acknowledgment; group revision invalidates prior business projections; a competing correction gets 409; ambiguous row rerun needs explicit correspondence; restricted search/export filters access before counts and serialization.
These are contract review cases only, not passing application tests.

### Phase 1 task handoff and exact unblock inputs

| Task | Status | Evidence / blocker |
| --- | --- | --- |
| P1-T01 | Complete | Fresh read-only inventory, explicit permission maps, matching detail/task IDs and one downloaded original hash; limits and untested restrictions documented above |
| P1-T02 | Blocked | Manifest schema, validator, Supplier A PDF and complete synthetic expected rows exist; independent owner source/page/value approval absent |
| P1-T03 | Blocked | All-six-type/B-layout/exception/annotated synthetic assets and seventeen-gate matrix prepared; P1-T02 approval absent, genuine difficult/handwritten evidence and approved layout comparison missing |
| P1-T04 | Blocked | Actual repository/text/version-2 vision connectivity pass; four-case diagnostic retains a quadrant-color failure; approved private document data flow and representative evaluation absent |
| P1-T05 | Blocked | Recommendations and decision register recorded; named foundational approvals absent |
| P1-T06 | Blocked | Concrete unsigned path/operation/record/failure contract proposal recorded; P1-T03/T04/T05 and owner walkthrough/sign-off unavailable |
| P1-T07 | Blocked | Runnable manifest/probe checks executed honestly; independent fixture and contract sign-off unavailable; no application/prompt/library changes |

To unblock, supply (1) named owner review of authorized Supplier A/B source mappings and every required header/row, plus an agreed exception/six-type fixture set with synthetic provenance explicit; (2) named document-to-model data-flow approval, with the passing version-2 connectivity evidence and its limitations acknowledged; (3) the runtime, identity/role, PO namespace/normalization, vendor/exclusion, money, upload-limit, target/backup decisions in the table above; and (4) sign-off on the resulting exact contracts with approved viewer/restricted-user fixtures.
No business approval or model permission is inferred from a historical demo, existing credentials, synthetic success, or an agent-authored proposal.
Real Overstock can be replaced by explicitly owner-approved synthetic coverage for the generic POC; it must never be relabeled as a client original.
Absent a missing-required-field exception policy, keep the default review block rather than requesting an unnecessary waiver.
The next phase is **2**, but its Phase 1 exit prerequisite is **not satisfied**.
