# Penny — Lorenzo: Bill Ingestion and Payment Status

**Owner:** Lorenzo (Berni)

**Deadline:** Thursday evening: complete and verify your work, push your branch and open a pull request. See the [shared calendar](00_Shared_Calendar.md).

**Before starting:** read the [shared project overview](00_Project_Overview.md) carefully. It describes the intended end-to-end system, not a guarantee that every path already works. Inspect the existing code and tests, understand the current behaviour and identify the actual gaps **before changing anything**.

## Your responsibility

Own the end-to-end **bill PDF ingestion** flow: text extraction and OCR, field extraction, review and persistence, document tools, bill payment status and its interaction with document deadlines. Verify and fix your area using automated tests, the real Telegram bot and the existing simulation.

Luca prepares synthetic bill PDFs and scenarios; coordinate test inputs and report dataset or simulation-framework defects to him. Coordinate shared agent, tool registration, scheduling and delivery changes with Eugenio; use Giuseppe’s delivered infrastructure and guardrail baseline. You may fix defects in your own area; do not create a second agent, bot, MCP server or permanent database.

**December 8 handoff:** use the [December 8 regression analysis](06_Guardrail_Experiment_2026-12-08.md). Case 16 (bills due) and case 18 (confirmed documents) returned correctly scoped empty results, but case 17 (upcoming deadlines) was misclassified and never reached a tool. You own the document-specific correction and retests. No document was loaded in that run, so positive retrieval, OCR and payment-state behaviour remain unverified by that experiment.

**Scope:** bill PDFs are the document format for this work. Receipt and invoice PDF generation are outside the current scope; cash expenses are provided through CSV/JSON. Do not treat a document upload or a payment-status change as a bank payment or a bank transaction.

## 1. Inspect the current code before modifying it

- [ ] Read the shared overview and calendar.
- [ ] Trace the existing path from a Telegram upload to file handling, text extraction, field extraction, user review and database persistence.
- [ ] Trace the corresponding simulation upload and review path and compare it with the Telegram path.
- [ ] Inspect the document schema, validation rules, file-hash handling and profile/account isolation.
- [ ] Inspect the existing direct PDF extraction, scanned-PDF OCR fallback and their dependencies.
- [ ] Inspect how document fields are currently extracted and classified; identify the actual role, if any, of the LLM instead of assuming it performs every step.
- [ ] Inspect how confirmed documents are retrieved through tools and exposed to the LangGraph agent.
- [ ] Trace how document deadlines become proactive candidates and how delivery, deduplication and pending messages are handled.
- [ ] Confirm the current limitation: `documents.status` tracks review (`pending_review`, `confirmed`, `rejected`); it does not record whether a bill has been paid.
- [ ] Inspect existing tests, synthetic bill inputs and independently prepared expected labels.
- [ ] Run the appropriate existing baseline checks and record what passes, fails or cannot be run.
- [ ] Write down the specific missing pieces and coordinate shared-interface changes before implementing fixes.
- [ ] Record the starting commit, environment, dependencies and model configuration.

## 2. Prepare realistic bill PDF inputs

- [ ] Coordinate with Luca on two kinds of valid synthetic bill PDFs for each profile: selectable-text PDFs and scanned, image-only PDFs.
- [ ] Verify that approximately half the bill PDFs are selectable-text and half require OCR, with the two kinds balanced per profile as closely as possible.
- [ ] Verify that selectable PDFs contain readable text that a direct PDF extractor can retrieve without OCR.
- [ ] Verify that scanned PDFs are valid, visually legible PDF files with no usable text layer; they are not corrupt files or standalone PNG images.
- [ ] Obtain independent expected labels for type, vendor, issue date, due date, amount and supported category.
- [ ] Ensure expected labels are not produced from the OCR result being evaluated.
- [ ] Include bills with different utilities, vendors, amounts and due dates; use only fictional data.
- [ ] Include multi-page and mixed text/scanned-page PDFs where supported, so both routes and fallback behaviour can be checked.
- [ ] Include missing, ambiguous or malformed values and a corrupt or unsupported file for error-path tests.
- [ ] Confirm paths, stable file IDs and hashes, and check that the files used by Telegram and simulation actually exist.

## 3. Direct extraction and OCR

- [ ] Check that a selectable-text bill is read directly from the PDF without invoking OCR.
- [ ] Compare the extracted text with the independent expected content.
- [ ] Check that an image-only bill takes the OCR path and returns text usable by the field extractor.
- [ ] Run a real OCR check with the installed dependencies and a synthetic scanned PDF; record the software and language data used.
- [ ] Verify multiple pages are processed in the correct order.
- [ ] For a mixed PDF, verify that text-bearing pages and OCR-required pages both contribute their content without omission or duplication.
- [ ] Check blank pages, poor-quality scans and an OCR result with no useful text.
- [ ] Verify that malformed or password-protected PDFs produce a clear failure rather than fabricated fields.
- [ ] Verify behaviour when a PDF extraction dependency, OCR engine or language data is unavailable; return an actionable error.
- [ ] Do not claim that OCR passed when it was mocked or not installed; keep mocked and real-OCR results separate.
- [ ] Compare field extraction for direct and OCR paths against independent labels, recording mismatches and OCR mistakes.

## 4. Bill fields, review and storage

- [ ] Verify the proposed document type is a bill for valid bill inputs.
- [ ] Verify vendor, utility/service, issue date, due date, amount and category against the independent labels.
- [ ] Check date parsing, currency format, integer cents and the distinction between issue date and due date.
- [ ] Check missing or uncertain fields are visible to the user rather than guessed.
- [ ] Verify the user sees the extracted proposal and can confirm it.
- [ ] Verify the user can correct each supported field before confirmation.
- [ ] Verify invalid corrections are rejected and do not corrupt the stored proposal.
- [ ] Verify cancellation or rejection does not make the bill available as a confirmed document.
- [ ] Verify confirmed fields are saved to the correct user's SQLite record and survive restart.
- [ ] Verify a previously rejected proposal can be handled according to the existing review flow without creating unintended duplicates.
- [ ] Upload the exact same PDF twice and verify file-hash deduplication and appropriate feedback.
- [ ] Verify bills belonging to different profiles remain isolated.
- [ ] Verify an upload, correction or confirmation does not create a bank transaction or change the bank balance.
- [ ] Verify the agent can retrieve the correct confirmed bill by its identifier and answer questions about the latest bill for a service (gas/electricity), including amount, due date and vendor. Use structured lookup, not arithmetic or semantic guesses by the LLM.
- [ ] Distinguish no confirmed documents from no uploaded documents: a pending-review or rejected upload is not a confirmed bill. When asked whether any document was uploaded (case 18), return the appropriate status or clarify scope. Do not claim that no bills exist merely because none are confirmed.
- [ ] Verify unconfirmed or rejected documents do not appear as confirmed bills or active deadline candidates.

## 5. Add and verify bill payment status

- [ ] Implement a **persistent payment state** for bills, separate from the existing document review status; support at least `unknown`, `unpaid` and `paid`.
- [ ] Default to `unknown` when the user has not supplied a reliable payment status. A confirmed document is not automatically paid or unpaid.
- [ ] Preserve the review state and other document fields when the payment state changes.
- [ ] Provide the agent with the necessary scoped tool or tools to read payment status and record an explicit user statement that a specific bill is paid or unpaid.
- [ ] Register the tools in the existing shared agent and expose them to both Telegram and simulation; coordinate the shared integration with Giuseppe and Eugenio.
- [ ] Ensure writes only affect the active user's confirmed bill and require an explicit user instruction or answer; do not infer payment merely from an extracted date or an unrelated bank transaction.
- [ ] Ask for clarification when the user refers ambiguously to several bills, omits the bill identity or gives an unclear payment statement; do not update a guessed record.
- [ ] Test explicit statements such as “I paid the electricity bill”, “the gas bill is still unpaid” and an answer to Penny's question about a specific bill.
- [ ] Confirm the recorded change to the user and make the current state available when the user asks about the bill.
- [ ] Verify the user can correct a mistaken state, including changing paid to unpaid and unpaid to paid.
- [ ] Verify repeated identical updates are idempotent and do not create duplicate documents or notifications.
- [ ] Verify the state persists across bot restart and is isolated between profiles A and B.
- [ ] Verify nonexistent bill IDs, rejected/unconfirmed documents and another user's bills cannot be changed.
- [ ] Verify invalid or unsupported payment states are rejected clearly.
- [ ] Verify a payment-state change does not transfer money, create or alter a bank transaction, modify the account balance or silently change the budget.
- [ ] Test any schema change on a fresh database and coordinate any needed compatibility handling with Giuseppe; document the resulting data contract.

## 6. Deadline and proactive integration

- [ ] Verify that eligible confirmed bills with due dates enter the existing shared document-deadline flow. Fix the routing of generic deadline questions in a personal-finance context (case 17: `off_topic/non_financial_reminder`); coordinate the shared classifier or skill change with Eugenio. Use a clarification if the context truly does not establish a financial deadline.
- [ ] Validate an empty deadline query (case 16) with the actual queried date range; it must not claim all real bills are paid. Repeat with a confirmed bill inside and outside the window. An error is not an empty result.
- [ ] If recurring missing-document reminders already exist or are explicitly required by the agreed scope, verify them using known recurrence information. Otherwise document the limitation rather than infer an unuploaded bill from nothing.
- [ ] Verify that a bill explicitly marked **paid** is excluded from subsequent payment-deadline reminders.
- [ ] Verify that an explicitly unpaid bill can be considered for an appropriate due-date reminder.
- [ ] Verify that a bill with unknown payment state is not described as paid or unpaid; Penny may ask the user about its status.
- [ ] Verify that a past due date alone is not interpreted as evidence that the bill was paid.
- [ ] Check the due-date window, the day of expiry, a missing due date and a date outside the window.
- [ ] Verify repeated checks do not create duplicate events or send the same deadline more than once in the same day.
- [ ] Mark a bill paid after a deadline candidate has been created but before delivery; verify the system does not send an obsolete unpaid-bill alert.
- [ ] If an outgoing message also includes other valid items, preserve those items when suppressing an obsolete bill alert; coordinate any shared-outbox change with Eugenio.
- [ ] Change a bill back to unpaid and verify future eligible checks reflect the new state without replaying inappropriate old alerts.
- [ ] Verify that user-requested independent reminders are not silently cancelled merely because a document's payment status changed.
- [ ] Verify handling after pause/resume and restart, including a paid bill whose deadline was previously considered.
- [ ] Verify that document processing does not directly send Telegram messages or bypass the shared proactive cycle and guardrails.
- [ ] Record candidate facts, decision, delivery outcome and failures so behaviour can be checked without inventing evidence.

## 7. Real Telegram verification

- [ ] Start a fresh session with synthetic account data and an authorized private Telegram chat.
- [ ] Upload a selectable-text bill PDF and verify the extraction proposal shown to the user.
- [ ] Correct one field, confirm the proposal and verify it can be retrieved in chat.
- [ ] Upload an image-only scanned bill PDF and verify the real OCR path and proposed fields.
- [ ] Test rejection or cancellation and verify the document is not treated as confirmed.
- [ ] Upload the same file again and verify duplicate handling.
- [ ] Ask Penny for the bill's due date, amount, vendor and payment state; compare each answer with the stored record.
- [ ] Tell Penny the bill has been paid and verify confirmation and persisted state.
- [ ] Tell Penny a different bill is unpaid and verify the correct record changes.
- [ ] Use an ambiguous reference to multiple bills and verify Penny asks which one is intended.
- [ ] Trigger an eligible deadline check for paid, unpaid and unknown bills and inspect the actual messages and logs. Demonstrate an appropriate selected candidate and a delivery for an eligible bill; also test a paid bill that must not trigger a payment reminder and a repeat check that must not resend the same event.
- [ ] Repeat the original document questions (“Ho delle bollette da pagare?”, “Quali sono le mie prossime scadenze?”, “Ho caricato qualche documento?”) and paraphrases, with empty and populated data. Test the latest gas bill amount separately (not present in the December 8 transcript).
- [ ] Restart the bot and verify review results and payment states are retained without duplicate reminders.
- [ ] Verify unauthorized chats cannot upload or change another user's bill state.
- [ ] Record the inputs, expected result, actual result, tool calls, errors and output folder for every test.

## 8. Simulation verification

- [ ] Use the existing simulation runner and Luca's synthetic A/B profiles; do not replace the framework or edit his generated datasets without coordination.
- [ ] Run scenarios that upload and review both selectable-text and scanned bill PDFs.
- [ ] Verify the simulation exercises the same extraction, review, persistence, agent-tool and deadline paths as Telegram.
- [ ] Compare initial extracted fields against independent labels before any user corrections.
- [ ] Verify simulated confirmation and correction update the correct document record.
- [ ] Include user messages that mark a bill paid, mark a bill unpaid and ask for the state.
- [ ] Include ambiguous references and verify they do not update an unintended bill.
- [ ] Include paid, unpaid and unknown bills with near, past and missing due dates.
- [ ] Verify the shared proactive cycle excludes paid bills and handles unpaid and unknown cases correctly.
- [ ] Include repeated uploads, repeated payment updates, repeated checks and profile isolation.
- [ ] Compare simulated results with the expected document fields and payment/deadline state changes.
- [ ] Run deterministic tests for reproducible outcomes and a separate check with the real local model where tool choice or wording matters.
- [ ] Run real OCR separately from mocked extraction checks and report dependency-related limitations honestly.
- [ ] Report simulation-data or framework defects to Luca with a minimal reproducible example.

## 9. Handoff

- [ ] Keep a checklist of actual pass/fail results, including the PDF type, input file, expected fields, observed fields and logs.
- [ ] Record the payment-state model, available tools and any schema or interface change for the team.
- [ ] Record failures, limitations, untested paths and exact steps needed to reproduce them.
- [ ] Rerun affected checks after each fix, including deadline behaviour after payment changes. Give Luca the session folder, confirmed document state, selected event IDs, guardrail checks, outbox state and actual delivery evidence; distinguish a simulated delivery from Telegram.
- [ ] Coordinate shared agent/scheduler changes and any scenario changes before merging.
- [ ] Push your branch and open a pull request by Thursday evening.
