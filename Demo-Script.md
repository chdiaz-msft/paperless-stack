# Prototype demo: from paper to a searchable PO file

## Live controller walkthrough

Run `.\app\start-lab.ps1 -Demo` from the repo root after [local installation](Documentation.md#isolated-synthetic-lab).
Open [Batches](http://127.0.0.1:58082/intake/) as `lab-operator` and keep sign-in off screen.
First launch prints the private initial-password file path.
The demo uses a separate local database, no Paperless sync or cloud inference, and only generated or verified synthetic PDFs.
Restarting preserves your work.

**Opening question:** “If the invoice is $44.40 below the order, how quickly can we find the paperwork that explains it?”

1. Click **Queue sample batch**.
   The worker separates seven pages across three PDFs into six documents, including a two-page order and four shipping records.
   Each run has fresh identifiers.
2. Open the PO ending in `-A`.
   Five documents are linked; the overstock sheet has no PO yet.
   Use **Preview** to check the invoice without leaving the results.
3. Expand **Order and invoice lines** and select product `00634`.
   The order shows 48 roller covers and the invoice bills 36 at $3.70 each.
   The invoice notes 12 on backorder, explaining the $44.40 difference between $693.60 and $649.20.
   Open the order's **Line 3** to verify it on page 2.
   This is a human comparison, not automated matching or a payment decision.
4. Return to **Batches** and open the newest **Overstock Sheet**.
   Read the dock note on page 4, enter its full `-A` reference and explain the source in **Review note**.
   **Approve review** indexes only this record.
   Open **History** to show the blank original, correction, actor and time.
5. Click the saved PO number to retrieve all six records.
   Follow the `-B` link on the bill of lading to show the same document under both orders.
   Return to `-A` and export CSV or JSON.
6. Open the **Pick List** and ask which marks, if any, certify receipt.
   Do not treat ordered or invoiced quantities as quantities received.

**Fallback:** Search `000123-A` for the original nine synthetic records if the worker is unavailable.
Use **Refresh batches** after a connection interruption.
Stop only the demo with `.\app\start-lab.ps1 -Demo -Stop`.

## Prepared synthetic workspace walkthrough

Use the [running isolated lab](http://127.0.0.1:58080/) or follow the [launch instructions](Documentation.md#isolated-synthetic-lab).
This is a **prepared synthetic library**, not a fresh live upload, client acceptance or payment approval. Keep sign-in off screen and leave the records unchanged.

1. As `lab-operator`, start in **Library** (22 documents). Search **PO number** `000123-A` with **Exact** (nine results). Point out both pick-list versions.
2. Open the Supplier A purchase order. Show **Page groups**: ten pages, eight documents, pages 1–3 together. Compare both rows to the PDF; use **Next page** and a `p. 1` evidence button to return. **Open PDF** is the original.
3. Return to the search. Open the Bill of Lading and point out both PO references. Search `000124-A` (four results) and show the same BOL. Try `00012`: zero exact, twelve with **Partial (contains)**.
4. Restore **Exact** and `000123-A`. Export **JSON** for relationships, provisional status and rows, and **CSV** for spreadsheet use. Show `1.2345`; CSV prefixes text with an apostrophe.
5. Open **Review queue**. Show why a missing PO needs human input. Do not rerun, save or approve in this library. Explain that a proposal is not an indexed fact.
6. Sign out between roles. `lab-viewer` sees the seeded records read-only; `lab-restricted` sees none. `laboperator` (no hyphen) has a separate repository-linked library of 11 documents; its exact A searches return five and four.

For a fresh upload and correction rehearsal, run the [isolated Edge suite](Documentation.md#synthetic-acceptance-boundary). It uploads Supplier A and exceptions, edits and approves on a disposable database, not against the live repository. If unavailable, disclose that the prepared walkthrough is a fallback. The separate v3 PO and invoice comparisons were prior runs, not live inference during this demo.

## Original Paperless-only walkthrough

Historical alternative only. The ports and missing-feature statements below refer to the original stack, not the isolated workspace above.

**Audience:** A controller or document-review operator.
**Length:** About 15 minutes, plus discussion.
**Presenter key:** **Do** is your action; **Say** is suggested wording; **Ask** is a discussion prompt.

This public script uses placeholders, not client records or verified fixture values.
Supply authorized local or synthetic PDFs before rehearsing.
Replace `<PO-A>`, `<PO-B>`, `<SUPPLIER-ORDER>`, `<INVOICE-ID>`, `<INVOICE-DATE>`, and `<INVOICE-TOTAL>` with values checked against those PDFs.
Find documents in your own library rather than assuming a document ID or result count.

## What this demo should accomplish

Show how an operator could find purchase-order paperwork, check the original, review computer-suggested information, and get a useful invoice summary.
Use everyday language: call Paperless the **document library** and Paperless-GPT the **reading assistant**.
Explain the extra browser tab as a temporary prototype arrangement, not the intended finished user experience.

**Important:** This is a prototype walkthrough, not a demonstration that the full required POC is complete.
Editable PO/invoice line items, automatic document separation, complete required-field extraction, and dependable multi-PO relationships are still missing.
Those are POC requirements, not optional enhancements.

## Before the audience joins

- Open and sign into the [document library](http://localhost:8000).
  Keep the [reading assistant](http://localhost:3002) and [invoice-summary page](http://localhost:3002/adhoc-analysis) in separate tabs.
- Set browser zoom so the PDF and its information are visible together.
  Close unrelated tabs and keep credentials and administrative settings off screen.
- Populate a dedicated demo library with authorized local or synthetic documents.
  Do not delete and reimport an existing library for the presentation.
  Rehearse searches for `<PO-A>` and `<PO-B>` and record the actual expected results locally.
- In the reading assistant, clear the master document selection before selecting an example.
  **Created date starts enabled: turn it off.**
  For this demo, turn off Title, Tags, Correspondent, and Document type too; leave only Custom fields enabled.
  Confirm Settings includes PO Number.
- Check that the selected packing list and invoice appear in both assistant pages.
  The recorded prototype listed only the first 25 queued documents; verify the installed version's behavior.
  Run the invoice-summary step **before applying suggestions**, because Apply removes that document from the manual queue.
- Keep an authorized local fixture folder available for the upload example.
  Have the selected invoice original and a previously generated summary available as a disclosed fallback.
  Do not apply new OCR text or change extraction settings during the demo.

### Your example cards

Locate these examples in your own library rather than relying on potentially inaccurate generated titles.

| Example | Open | What to show |
| --- | --- | --- |
| Supplier A purchase order | Find the selected purchase order in the library | The purchase order associated with `<PO-A>` |
| Supplier A annotated pick list | Find the selected annotated pick list | Original handwritten marks and a human review |
| Supplier B packing list | Find the selected packing list | Customer PO `<PO-B>`, distinct from `<SUPPLIER-ORDER>` |
| Supplier B invoice | Find the selected invoice | Check `<INVOICE-ID>`, `<INVOICE-DATE>`, and `<INVOICE-TOTAL>` against the original |

These placeholders are not ground-truth values or permission to accept a model answer.
Confirm each against the original on screen.
Avoid using a saved title as invoice-number evidence; it may contain an OCR error.

## 1. Start with the operator's problem - 1 minute

**Do:** Show the document library, not a configuration screen.

**Say:**

> "The goal is to spend less time looking for paperwork and typing information from it.
> Imagine someone gives you a PO number and asks, 'Can you find the order, invoice, and shipping paperwork?'
> We want one place to find those documents, see the original, and check the important information."
>
> "Today I'll show you that basic journey using our authorized demo documents.
> This is a working prototype, not a finished accounting system.
> Some information is already loaded, and the computer's suggestions still need a person to check them."

**Ask:** "Is finding the paperwork usually the slow part, checking it, or both?"

Allow a short answer, then connect it to the next step.

## 2. Show how paperwork enters - 1 minute

**Do:** Open the library dashboard and point to its upload area.
Explain that PDFs can be selected together.
The demonstration documents have already been loaded; say so before showing their results.

**Say:**

> "This is the front door.
> We can bring in PDF files here, including several files at once.
> The system keeps the original and reads the text so we can search it.
> Your sample documents are already loaded for today, so we don't have to wait for every scan."
>
> "There is an important distinction: several separate PDF files are different from one scan containing several business documents.
> Automatically separating that mixed scan correctly is still work we need to finish."

**Optional live action:** Upload an unchanged PDF already present in the dedicated demo library.
If it already exists, expect **"Document already exists."**
Show the existing document rather than deleting it or repeatedly retrying.
Skip this action if you do not want an expected rejection message during the main presentation.

**Say, if shown:**

> "This exact file is already here, so the prototype stops us creating another copy.
> That doesn't mean two different scans of the same PO should be thrown away.
> An annotated copy can contain information we need to keep."

Do not present duplicate rejection as a successful new upload or a complete duplicate/version audit trail.

## 3. Find a PO's paperwork - 2 minutes

**Do:** In the library Search box, enter the checked value for `<PO-A>` and press Enter.
Point out the related document types and distinct annotated scans actually present in your fixtures.
Open the selected purchase order.

**Say:**

> "I don't need to remember which folder somebody put this in.
> I start with the PO number.
> Here we can bring up several kinds of paperwork connected with the same order."
>
> "We can open the original instead of trusting a filename or a summary.
> That gives us something concrete to check whenever a number looks wrong."

**Do:** Point out the PDF, page controls, and editable document information.
If useful, open Content to show the searchable text, then return to the document details.
Show Download as the way to retrieve a copy of the document.

**Say:**

> "The scan is the evidence; the searchable information helps us find and use it.
> If those disagree, we check the scan."

**Presenter caution:** This demonstrates text-based retrieval, not guaranteed exact PO matching.
Do not equate source-file counts with correctly separated business-document counts.
Use an authorized mixed-document scan and a bill of lading referencing two POs to demonstrate these limitations.
Automatic separation and finding every related document under either PO remain unfinished.

## 4. Show a sensible human review - 3 minutes

**Do:** Open the selected annotated pick list.
Show the checked `<PO-A>` reference, handwritten marks, and distinct scans in the search results.
Keep the original visible.

**Say:**

> "This is where keeping the original matters.
> We have circles and handwritten marks that an operator understands.
> The computer shouldn't silently decide what those marks mean."
>
> "For example, ordered, shipped, and actually received are different quantities.
> We shouldn't call something 'received' just because an ordered quantity is circled."

**Ask:** "Who marks this sheet, and do the circles mean the goods were physically counted when they arrived?"

Follow with: "How do you record shortages, damaged goods, or a partial delivery?"

**Do:** After checking the printed PO against the saved PO Number, open Notes.
If you want a visible save action, add a note stating that the selected PO was checked against the original and receipt quantities remain unconfirmed.
Save the note and show it after reopening the document.
Do not change a correct value just to stage an error.

**Say:**

> "We can keep a review note with the document so the next person knows what was checked.
> This is a record of our review, not approval to pay an invoice."
>
> "Today the documents are deliberately held for manual review.
> The finished POC still needs specific warnings for missing or uncertain fields, plus editable item rows.
> It does not yet reliably detect every problem by itself."

The current internal review label is `paperless-gpt-manual`.
If the audience notices it, call it a temporary "needs checking" label, not a completed approval workflow.

## 5. Let the assistant suggest a PO number - 2 minutes

**Do:** Open the selected Supplier B packing list in the library.
Find the checked customer PO `<PO-B>` and contrast it with `<SUPPLIER-ORDER>`.
Switch to the reading assistant.
Clear the master selection, select only that packing list, and confirm only Custom fields is enabled.
Click **Generate suggestions**.
Leave the result unapplied until after the next step.

**Say:**

> "Now let's ask the assistant to suggest the PO number instead of typing it.
> This page has several numbers, so it has to choose the customer's PO-not the supplier's own order number."
>
> "We compare its suggestion with the original before saving anything.
> A suggestion is a draft, not a fact just because the computer produced it."

**Do:** Compare the suggested PO with the checked `<PO-B>` value on the PDF.
If it is missing or different, say so and demonstrate review rather than describing it as correct.
Do not accept unrelated suggestions.

**Say:**

> "The PO number is the extra searchable field we've configured so far.
> The full POC needs more: the right fields for each document type, and separate editable rows for PO and invoice items.
> Reading a table as text is not the same as storing those item rows."

## 6. Answer a practical invoice question - 2 minutes

**Do:** Open [Ad-hoc Analysis](http://localhost:3002/adhoc-analysis).
Click **Select None**, then select only the chosen Supplier B invoice and packing list.
Click **Reset to Default** to use the standard invoice-summary instructions, then **Start Analysis**.
Do not edit its template during the presentation.

**Say:**

> "Here's a simple controller question: 'Which of these documents are invoices, and what do they total?'
> I'm deliberately including a packing list.
> We don't want shipping paperwork counted as another bill."

**Do:** Compare the returned table with the invoice original.
The result should match the checked `<INVOICE-ID>`, `<INVOICE-DATE>`, and `<INVOICE-TOTAL>`, excluding the packing list.
If the live result differs, check it rather than substituting expected values.

**Say:**

> "This gives us a quick draft summary to check.
> It should include the invoice and leave out the packing list.
> This report doesn't post anything, authorize payment, or prove that the order was fully received."
>
> "Also, this summary is not a saved invoice register.
> Invoice numbers, totals, and item rows still need to become proper saved fields in the next build."

## 7. Save only what you have checked - 1 minute

**Do:** Return to the packing-list suggestion.
If its PO is correct, confirm no unrelated changes are selected and click **Apply**.
If the screen cannot isolate the reviewed change, leave it unapplied.
Return to the selected packing list in the library and reload to show its saved PO Number.

**Say:**

> "This is the handoff: the assistant suggests, a person checks, and only the checked information is saved.
> If this sample already had the right PO, we're confirming the saved value, not claiming we discovered a new one."

Applying removes this example from the assistant's manual queue.
That is queue behavior, not proof that all required fields were validated.
Do not promise a new field-change history entry for an unchanged PO.
Use the note from step 4 to show a visible new review record.

## 8. Close with the decision, not the technology - 2 minutes

**Do:** Return to the PO search results.

**Say:**

> "The useful part you can see today is a searchable document library, access to the original, reviewed PO suggestions, and a draft invoice summary.
> The goal is less hunting and retyping, without hiding the paperwork behind a computer's answer."
>
> "Before calling the POC complete, we still need the full required fields, editable PO and invoice items, reliable splitting of mixed scans, and links that handle more than one PO on a document.
> We also need clearer exception handling so missing or uncertain information cannot look finished."
>
> "The later opportunity is comparing what was ordered, received, and invoiced.
> That is separate from today's demo, and it depends on confirming how your receiving paperwork is actually used."

**Ask:** "Would this fit the way your team looks up and checks a PO file?"

Then ask: "Which documents are hardest to find, and which details would you need beside the scan before you'd trust the result?"

Finish by agreeing on representative examples and what counts as an acceptable result-not by promising an accuracy percentage or production date.

## Presenter reference: published POC scope

The current scope is six document types.
"Packing slip" is a business alias for Packing List, not an extra seventh type.
The prototype's existing type names do not yet match the required controlled list.
In particular, its pick-list label does not establish a confirmed receiving record, and Overstock Sheet is not configured.

Every type needs PO number, document type, vendor, and document date, with an explicit review path when a required value is unavailable.
The deploying organization itself must not be captured as the vendor.

| Required type | Additional required header information | Item-row requirement |
| --- | --- | --- |
| Purchase Order | Total amount | Structured, editable rows required in the POC |
| Invoice | Invoice number and total amount | Structured, editable rows required in the POC |
| Packing List | Shipment number | Structured row extraction can follow later |
| Bill of Lading | BOL number; multiple PO links where applicable | Structured row extraction can follow later |
| Pick List | No additional required header beyond the shared fields | Do not interpret handwriting as confirmed receipt counts |
| Overstock Sheet | No additional required header beyond the shared fields | Missing or handwritten PO needs review |

The published [implementation plan](POC-Implementation-Plan.md#2-scope-and-required-data) requires structured PO/invoice row storage and editing in this POC.
Automated three-way reconciliation remains later.
Freight/service/expense invoice workflows, the separate Receiver type, payment approvals, GL coding, and ERP posting are outside this POC.

### If something goes wrong, or the audience asks

| Situation | What to do or say |
| --- | --- |
| Live analysis is slow or fails | Stop waiting after about a minute and use the original plus a clearly identified earlier result: "This is from our earlier run, not a live answer." |
| A number or title is wrong | "That's why we keep the original beside the information and require review." Do not apply it or quietly substitute the expected result. |
| A document disappears from the assistant | Apply removes its review-queue label; the original is still in the library. Do not reupload it to restore the queue. |
| Audience asks whether everything is captured | "The prototype has only PO Number recorded as a configured extracted custom field; verify the current configuration before presenting additional fields." |
| Audience asks about scan quality | "Sideways scans have produced wrong values; successful processing is not proof of accurate reading." Do not run OCR on those examples live. |
| Audience asks about matching invoice and PO totals | "Related paperwork is not a reconciled transaction; automatic matching isn't implemented." |
| Audience asks about non-English tags | "Suggestions still need checking." Avoid promising that prompts guarantee language or accuracy. |
| Audience asks whether documents stay entirely on this machine | Explain the configured provider's actual data flow and confirm permission before using a cloud service. |
| Audience asks about security, scale, or recovery | "Those need a production assessment; this demonstration isn't a security, load, or disaster-recovery sign-off." |

## Basis and boundaries

The published scope and acceptance gates are in [POC-Implementation-Plan.md](POC-Implementation-Plan.md).
Private business-context, field-specification, E2E-demo, inventory, and mapping documents are not distributed and are not prerequisites for running the generic stack.
Client-specific acceptance still requires authorized source PDFs, reviewed expected values, and owner decisions identified in the plan.
Current tested behavior and limitations are recorded in [Documentation.md](Documentation.md#demo-verification-2026-11-16).
Historical verification does not establish the behavior of a fresh clone or its fixtures.
This script does not add the missing application capabilities or change source documents.
