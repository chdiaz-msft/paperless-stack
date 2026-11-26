# Document classification and extraction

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
