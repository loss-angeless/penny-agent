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

- [x] Read the shared overview and calendar.
- [x] Trace the existing path from a Telegram upload to file handling, text extraction, field extraction, user review and database persistence.
- [x] Trace the corresponding simulation upload and review path and compare it with the Telegram path.
- [x] Inspect the document schema, validation rules, file-hash handling and profile/account isolation.
- [x] Inspect the existing direct PDF extraction, scanned-PDF OCR fallback and their dependencies.
- [x] Inspect how document fields are currently extracted and classified; identify the actual role, if any, of the LLM instead of assuming it performs every step.
- [x] Inspect how confirmed documents are retrieved through tools and exposed to the LangGraph agent.
- [x] Trace how document deadlines become proactive candidates and how delivery, deduplication and pending messages are handled.
- [x] Confirm the current limitation: `documents.status` tracks review (`pending_review`, `confirmed`, `rejected`); it does not record whether a bill has been paid.
- [x] Inspect existing tests, synthetic bill inputs and independently prepared expected labels.
- [x] Run the appropriate existing baseline checks and record what passes, fails or cannot be run.
- [x] Write down the specific missing pieces.
- [ ] Coordinate shared-interface changes before implementing fixes.
- [x] Record the starting commit, environment, dependencies and model configuration.

**Inspection baseline (9 December 2026):** Starting commit `0b199aa044cf2d540dd211d0528b949f0acc5cca` on `document_intelligence`. The checked-in Conda environment specifies Python 3.11; the inspected local runtime was Python 3.14.10. Installed document dependencies were pypdf 6.21.4, PyMuPDF 1.28.2, Pillow 11.3.0 and pytesseract 0.3.13. Tesseract 5.5.1 and the `eng`/`ita` language data were available. `config/normal.yml` selected Ollama model `qwen3.5:9b-q4_K_M` (installed locally at inspection). `python -m unittest discover -s tests -v` passed all 116 tests. `python -m pytest -q` could not start because pytest plugin autoload failed with `ModuleNotFoundError: platformdirs.pytest_plugin`. The primary gaps identified are persistent bill payment state and its scoped agent tools, its interaction with deadline/outbox delivery, and the case-17 deadline-question routing; shared-interface coordination remains pending.

## 2. Prepare realistic bill PDF inputs

- [ ] Coordinate with Luca on two kinds of valid synthetic bill PDFs for each profile: selectable-text PDFs and scanned, image-only PDFs.
- [ ] Verify that approximately half the bill PDFs are selectable-text and half require OCR, with the two kinds balanced per profile as closely as possible.
- [x] Verify that selectable PDFs contain readable text that a direct PDF extractor can retrieve without OCR.
- [ ] Verify that scanned PDFs are valid, visually legible PDF files with no usable text layer; they are not corrupt files or standalone PNG images.
- [ ] Obtain independent expected labels for type, vendor, issue date, due date, amount and supported category.
- [ ] Ensure expected labels are not produced from the OCR result being evaluated.
- [ ] Include bills with different utilities, vendors, amounts and due dates; use only fictional data.
- [ ] Include multi-page and mixed text/scanned-page PDFs where supported, so both routes and fallback behaviour can be checked.
- [ ] Include missing, ambiguous or malformed values and a corrupt or unsupported file for error-path tests.
- [ ] Confirm paths, stable file IDs and hashes, and check that the files used by Telegram and simulation actually exist.

**Available PDF inputs checked (9 December 2026):** Four selectable-text bills (`A/A_gas_bill_latest.pdf`, `A/A_electricity_bill_latest.pdf`, `B/B_gas_bill_latest.pdf`, `B/B_electricity_bill_latest.pdf`) and one scanned bill (`A/A_gas_bill_previous_scan.pdf`) exist with independent `.labels.json` files. Files are readable, and all seven parsed fields match their labels. SHA-256 values are recorded in the committed simulation manifest for the four generated text PDFs; the manually created scanned PDF has SHA-256 `a32a07270f04c7db1a152302766d4131f39984940ae5cc200620417badea0d8c`. This set is not yet balanced per profile: B has no scanned bill. Profile-balanced inputs, multi-page/mixed PDFs and error cases remain pending.

## 3. Direct extraction and OCR

- [x] Check that a selectable-text bill is read directly from the PDF without invoking OCR.
- [x] Compare the extracted text with the independent expected content.
- [x] Check that an image-only bill takes the OCR path and returns text usable by the field extractor.
- [x] Run a real OCR check with the installed dependencies and a synthetic scanned PDF; record the software and language data used.
- [ ] Verify multiple pages are processed in the correct order.
- [ ] For a mixed PDF, verify that text-bearing pages and OCR-required pages both contribute their content without omission or duplication.
- [ ] Check blank pages, poor-quality scans and an OCR result with no useful text.
- [ ] Verify that malformed or password-protected PDFs produce a clear failure rather than fabricated fields.
- [ ] Verify behaviour when a PDF extraction dependency, OCR engine or language data is unavailable; return an actionable error.
- [ ] Do not claim that OCR passed when it was mocked or not installed; keep mocked and real-OCR results separate.
- [x] Compare field extraction for direct and OCR paths against independent labels, recording mismatches and OCR mistakes.

**Real extraction results (9 December 2026):** Tesseract 5.5.1 with `eng` and `ita` language data processed `simulation/documents/A/A_gas_bill_previous_scan.pdf`; `pypdf` found no text layer, and OCR returned text usable by the field parser. The other four bills contained selectable text. For all five PDFs, `document_type`, `service_type`, `vendor`, `amount_cents`, `issue_date`, `due_date` and `category` matched the independent labels (no mismatches). Telegram displayed the scanned bill proposal (`Gas Demo`, gas, `39.16 EUR`, issue date `2026-07-31`, due date `2026-08-20`, utilities), accepted confirmation, and later returned `39.16 EUR` for the gas-bill question. Multi-page/mixed PDFs, poor/blank scans, corrupt or password-protected PDFs and dependency-failure handling remain unverified.

## 4. Bill fields, review and storage

- [x] Verify the proposed document type is a bill for valid bill inputs.
- [x] Verify vendor, utility/service, issue date, due date, amount and category against the independent labels.
- [x] Check date parsing, currency format, integer cents and the distinction between issue date and due date.
- [ ] Check missing or uncertain fields are visible to the user rather than guessed.
- [x] Verify the user sees the extracted proposal and can confirm it.
- [x] Verify the user can correct each supported field before confirmation.
- [x] Verify invalid corrections are rejected and do not corrupt the stored proposal.
- [x] Verify cancellation or rejection does not make the bill available as a confirmed document.
- [x] Verify confirmed fields are saved to the correct user's SQLite record and survive restart.
- [x] Verify a previously rejected proposal can be handled according to the existing review flow without creating unintended duplicates.
- [x] Upload the exact same PDF twice and verify file-hash deduplication and appropriate feedback.
- [ ] Verify bills belonging to different profiles remain isolated.
- [x] Verify document upload and confirmation do not create a bank transaction or change the bank balance.
- [x] Verify a correction does not create a bank transaction or change the bank balance.
- [ ] Verify the agent can retrieve the correct confirmed bill by its identifier and answer questions about the latest bill for a service (gas/electricity), including amount, due date and vendor. Use structured lookup, not arithmetic or semantic guesses by the LLM.
- [ ] Distinguish no confirmed documents from no uploaded documents: a pending-review or rejected upload is not a confirmed bill. When asked whether any document was uploaded (case 18), return the appropriate status or clarify scope. Do not claim that no bills exist merely because none are confirmed.
- [ ] Verify unconfirmed or rejected documents do not appear as confirmed bills or active deadline candidates.

## 5. Add and verify bill payment status

- [x] Implement a **persistent payment state** for bills, separate from the existing document review status; support at least `unknown`, `unpaid` and `paid`.
- [x] Default to `unknown` when the user has not supplied a reliable payment status. A confirmed document is not automatically paid or unpaid.
- [x] Preserve the review state and other document fields when the payment state changes.
- [x] Provide the agent with the necessary scoped tool or tools to read payment status and record an explicit user statement that a specific bill is paid or unpaid.
- [x] Register the tools in the shared document-tool factory used by Telegram and simulation.
- [ ] Coordinate the shared agent/tool integration with Giuseppe and Eugenio before merging.
- [x] Ensure writes only affect the active user's confirmed bill and require an explicit user statement; do not infer payment merely from an extracted date or an unrelated bank transaction.
- [x] Ask for clarification when the user refers ambiguously to several bills or omits a usable service/vendor reference; do not update a guessed record.
- [x] Use an explicitly stated due date together with service/vendor to resolve otherwise ambiguous same-vendor bills; preserve ambiguity when multiple bills still match.
- [x] Test explicit paid and unpaid statements with deterministic graph/tool tests.
- [x] Test an answer to Penny's question about a specific bill; ambiguous-reference clarification is covered by deterministic tests and remains to be verified in Telegram.
- [x] Confirm the recorded change to the user and make the current state available through document lookup.
- [x] Verify the user can correct a mistaken state, including changing paid to unpaid and unpaid to paid.
- [x] Verify repeated identical updates are idempotent and do not create duplicate documents or notifications.
- [x] Verify persistence across reopening the database and isolation between profiles A and B.
- [ ] Verify the state persists after a real bot restart.
- [x] Verify nonexistent bill IDs, rejected/unconfirmed documents and another user's bills cannot be changed.
- [x] Verify invalid or unsupported payment states are rejected clearly.
- [x] Verify a payment-state change does not transfer money, create or alter a bank transaction, modify the account balance or silently change the budget.
- [x] Test the schema on a fresh database, migrate an existing database and document the resulting data contract.
- [ ] Coordinate the schema/compatibility change with Giuseppe.

**Core payment-state implementation (9 December 2026):** `documents.payment_status` is separate from review `status`, defaults to `unknown`, and is migrated for existing session databases. The shared document tools expose payment status and allow explicit paid/unpaid updates only for a confirmed bill belonging to the active profile. A clear non-question paid/unpaid statement deterministically invokes the write tool; it resolves only a unique confirmed bill from the statement's vendor/service reference, otherwise asking for clarification. Document-type filters reject unsupported values rather than returning misleading empty results. Deterministic tests cover both states, correction, idempotency, ambiguity, invalid input, profile isolation, persistence after reopening the database, and unchanged transactions, balance and budgets. Telegram confirmed the unknown state can be retrieved, and the paid update and subsequent status lookup both succeeded for a uniquely identified synthetic bill. Telegram verification of payment-state persistence after bot restart remains open; team coordination remains open.

## 6. Deadline and proactive integration

- [x] Verify that eligible confirmed bills with due dates enter the existing shared document-deadline flow.
- [x] Route generic deadline questions in a personal-finance context to account data (case 17), rather than `off_topic/non_financial_reminder`; clarify if recent context does not establish a financial deadline.
- [ ] Coordinate the shared classifier/routing change with Eugenio before merging.
- [x] Validate an empty deadline query (case 16) with the actual queried date range; it must not claim all real bills are paid. Repeat with a confirmed bill inside and outside the window. An error is not an empty result.
- [x] No recurring-bill or missing-document inference is implemented; document the limitation and do not infer an unuploaded bill without recurrence information.
- [x] Verify that a bill explicitly marked **paid** is excluded from subsequent payment-deadline reminders.
- [x] Verify that an explicitly unpaid bill can be considered for an appropriate due-date reminder.
- [ ] Verify that a proactive reminder for a bill with unknown payment state does not describe it as paid or unpaid; Penny may ask the user about its status.
- [x] Verify that a past due date alone is not interpreted as evidence that the bill was paid.
- [x] Check the due-date window, the day of expiry, a missing due date and a date outside the window.
- [x] Verify repeated checks do not create duplicate events or send the same deadline more than once in the same day.
- [x] Use reminder stages at 7, 3 and 1 days before the bill due date. Suppress duplicate wakes/retries for an already-handled stage, even after restart.
- [x] If one or more stages were missed while Penny was offline, catch up only the most recent missed stage at the next wake and retain future stages.
- [x] Mark a bill paid after a deadline candidate has been created but before delivery; verify the system does not send an obsolete unpaid-bill alert.
- [x] If an outgoing message also includes other valid items, preserve those items when suppressing an obsolete bill alert by releasing them for a fresh decision on the next wake.
- [ ] Coordinate the shared outbox change with Eugenio before merging.
- [x] Change a bill back to unpaid and verify future eligible checks reflect the new state without replaying inappropriate old alerts.
- [x] Verify that user-requested independent reminders are not silently cancelled merely because a document's payment status changed.
- [x] Verify handling after pause/resume and engine restart, including a paid bill whose deadline was previously considered.
- [x] Verify that document processing does not directly send Telegram messages or bypass the shared proactive cycle and guardrails.
- [x] Record candidate facts, decision, delivery outcome and failures so behaviour can be checked without inventing evidence.

**Deadline integration verified (9 December 2026):** Confirmed bills with due dates enter the shared provider/outbox flow; paid bills are excluded, while unpaid and unknown status are preserved in candidate facts. The inclusive window includes today and its final day, and excludes overdue, missing-date and out-of-window documents. Before delivery the outbox rechecks bill status; if a bill became paid, the combined message is cancelled and other candidates and independent reminders are released for a fresh decision on the next wake. Tests verify the stale bill is not sent, other items remain deliverable, and a bill changed back to unpaid can be considered again after engine restart. Case 17 routes to document lookup when recent context mentions bills/payments and asks for clarification when it does not. The user manually confirmed that an unknown status is reported as unknown in an account query; proactive reminder wording for unknown status still needs a real local-model/Telegram check. Shared routing/outbox changes require coordination with Eugenio before merging. No recurring-bill schedule is available, so missing bills are not inferred.

**Reminder cadence decision (10 December 2026):** The user selected reminders at seven, three and one days before a bill's due date, with only the most recent missed stage caught up after downtime. This replaces the earlier daily cadence decision. Stage-specific event identities prevent duplicate sends of one stage across same-day wakes and restarts, while later stages remain independently eligible. Deterministic tests cover the three stages, catch-up stage selection, legacy daily-alert deduplication and same-stage suppression. Coordinate the shared-cycle policy with Eugenio before merging.

## 7. Real Telegram verification

- [ ] Start a fresh session with synthetic account data and an authorized private Telegram chat.
- [x] Upload `simulation/documents/A/A_gas_bill_previous_scan.pdf`, inspect the extracted proposal, confirm it and retrieve its amount in chat. Observed result: `utilities`, `gas`, `39.16 EUR`; proposal dates: `2026-07-31` and `2026-08-20`.
- [x] Upload a selectable-text bill PDF and verify the extraction proposal shown to the user. User reported a successful Telegram test with the expected proposal.
- [x] Correct supported fields, confirm the proposal and verify the corrected value can be retrieved in chat.
- [x] Upload an image-only scanned bill PDF and verify the real OCR path and proposed fields.
- [x] Test rejection or cancellation and verify the document is not treated as confirmed.
- [x] Re-upload a rejected file and verify it returns to review without creating a second document; upload a confirmed file again and verify duplicate handling.
- [ ] Ask Penny for the bill's due date, amount and vendor; compare each answer with the stored record.
- [x] Ask Penny for the payment state of a specific confirmed bill and verify the result matches the stored state.
- [x] Tell Penny the bill has been paid and verify confirmation and the subsequent status lookup.
- [x] Tell Penny a different bill is unpaid and verify the correct record changes.
- [x] Use an ambiguous reference to multiple bills and verify Penny asks which one is intended.
- [ ] Trigger eligible deadline checks for paid, unpaid and unknown bills at the 7-, 3- and 1-day milestones. Inspect messages and logs, including catch-up after downtime, same-stage deduplication, exclusion of paid bills, and correct unknown-status wording.
- [ ] Repeat the original document questions (“Ho delle bollette da pagare?”, “Quali sono le mie prossime scadenze?”, “Ho caricato qualche documento?”) and paraphrases, with empty and populated data. Test the latest gas bill amount separately (not present in the December 8 transcript).
- [x] Restart the bot using the same session and verify the confirmed document can be retrieved again.
- [x] Verify payment states are retained after a bot restart using the same session. User-reported on 10 December 2026; no session or log path was recorded.
- [ ] Verify deadline reminders are not duplicated after restart.
- [ ] Verify unauthorized chats cannot upload or change another user's bill state.
- [ ] Record the inputs, expected result, actual result, tool calls, errors and output folder for every test.

**User-reported Telegram review checks (9 December 2026):** The user reports all six guided checks passed. `A_electricity_bill_latest.pdf` showed Power Demo, electricity, `91.59 EUR`, issue date `2026-11-02`, due date `2026-11-22` and utilities. Corrections to `vendor`, `document_type`, `service_type`, `amount_cents`, `issue_date`, `due_date` and `category` were accepted, confirmed and retrievable; the invalid date `2026-02-30` was rejected while the proposal remained intact. Cancelling and re-uploading the same file returned it to review without a second document; uploading an already-confirmed scanned A bill reported its duplicate/current status. The user also reports verifying that the balance was unchanged after correction, upload and confirmation; the confirmed document remained retrievable after restart with the same session. These are user-reported manual results; payment-state and reminder persistence were not part of these checks.

**User-reported payment-state Telegram check (9 December 2026, 20:16–20:22):** Uploaded and confirmed `Penny_test_electricity_A.pdf`; Penny first reported its state as unknown. After `Ho pagato la bolletta elettrica Power Demo Test A.`, Penny confirmed `Ho registrato la bolletta come pagata.` A subsequent question returned `La bolletta è stata pagata` and the structured fact `payment status: paid`.

**User-reported Telegram payment/deadline checks (10 December 2026):** In session `output/2026-12-10_12-43-56_91006a13`, the user confirmed A and B, marked A paid and B unpaid, corrected B from paid back to unpaid, and confirmed a service-only payment statement correctly asks which of the two electricity bills was meant. Re-uploading B reported the existing confirmed document. The user subsequently verified selection by due date and payment-state persistence after restarting the bot with the same session; no separate log path was recorded for these checks. The 15:11 proactive log records B as the sole deadline candidate (`unpaid`, due 16 December); Qwen selected it and Telegram delivery status was `sent`. Paid A was excluded. The delivered message contained the correct amount, due date and unpaid status. Same-day repeated live delivery and a live unknown-state reminder have not been verified. Earlier in the chat, Qwen misclassified “Power” as a service and failed the vendor lookup; the vendor-filter fix was subsequently tested with Qwen against a copy of the session DB, but still needs a live Telegram retest.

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
- [x] Exercise the existing simulation runner with profile A, a synthetic bill upload, review/confirmation, an unknown-state lookup, an explicit paid statement and a follow-up lookup; verify the persisted state. This is a deterministic integration test with mocked text extraction and scripted model/guardrail doubles, not an OCR or live-model result.
- [x] Run focused document/payment/reminder/proactive tests: 44 passed with `$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'; python -m pytest tests\test_document_integration.py tests\test_document_payment_status.py tests\test_document_reminders.py tests\test_document_queries.py tests\test_central_proactive.py -q`. Plugin autoload had to be disabled because the environment's `platformdirs.pytest_plugin` is unavailable.

## 9. Handoff

- [ ] Keep a checklist of actual pass/fail results, including the PDF type, input file, expected fields, observed fields and logs.
- [ ] Record the payment-state model, available tools and any schema or interface change for the team.
- [ ] Record failures, limitations, untested paths and exact steps needed to reproduce them.
- [ ] Rerun affected checks after each fix, including deadline behaviour after payment changes. Give Luca the session folder, confirmed document state, selected event IDs, guardrail checks, outbox state and actual delivery evidence; distinguish a simulated delivery from Telegram.
- [ ] Coordinate shared agent/scheduler changes and any scenario changes before merging.
- [ ] Push your branch and open a pull request by Thursday evening.
- [x] Record the current deterministic simulation-test result and its limitations above; Telegram results remain user-reported and are not backed by a saved event-log path in this handoff.
