# Penny — Luca: Simulation, Report and Slides

**Owner:** Luca

**Deadline:** Thursday evening: complete the assigned work, push your branch and open a pull request. See the [shared calendar](00_Shared_Calendar.md).

**Before starting:** read the [shared project overview](00_Project_Overview.md) carefully. It explains the intended Telegram, bank, cash, document, agent and simulation flows. It is the target to verify, not evidence that every path already works.

## Your responsibilities

1. Prepare **two distinct, reproducible 90-day simulation scenarios** and verify the data, runner, expected results and experiment procedure, then own the regression evaluation and final experiment evidence on Friday.
2. Study the project and create the **LaTeX structure and drafts for both the report and the slides under `docs/`**. Make the presentation visual and accurate; leave placeholders for results that have not yet been measured.

You own simulation data, scenarios, simulation-specific fixes, experiment preparation and the first report/slide drafts. Coordinate shared financial or proactive logic with Eugenio and bill extraction and document rules with Lorenzo (Berni). Use the core/MCP and guardrail baseline already delivered by Giuseppe; escalate only integration blockers. Document bugs with evidence; do not silently change someone else's component.

**December 8 handoff:** the [December 8 regression analysis](06_Guardrail_Experiment_2026-12-08.md) is the starting regression record, not a final benchmark. It contains 30 real Telegram turns and one proactive check. Own the independent retests and consolidate the remaining defects; Eugenio implements financial/shared routing and proactive fixes, Lorenzo implements document-specific fixes. Do not rebuild their modules or duplicate their patches.

**Document scope:** remove receipt and other non-bill PDFs from the synthetic-document script and scenarios. Prepare and test bill-only PDFs and independent labels without waiting for Lorenzo's confirmation. Coordinate findings with him; do not present any document behaviour as verified until it has actually passed the relevant checks.

## 1. Understand the system and establish a baseline

- [ ] Read the shared overview and the calendar before making changes.
- [ ] Read the simulation README, scenario loader, runner, result writer and existing tests.
- [ ] Read the profile generator, reference calculations, document generator and scenario builder.
- [ ] Before editing, trace the existing data and document-generation paths, run appropriate baseline checks and identify what already works and what needs changing.
- [ ] Inspect how the Telegram interface, LangGraph agent, guardrails, Revoloot MCP, financial tools, scheduler and document pipeline connect.
- [ ] Distinguish the **intended behaviour** in the shared overview from behaviour confirmed by code or tests.
- [ ] Record the starting commit, branch, environment, dependencies and model configuration.
- [ ] Check the actual A and B generated configurations: the general configuration currently says 90 days, while the profile scenario builder and generated A/B configs use 14 days. Fix and verify the entire generation path; changing only one YAML value is not enough.
- [ ] List stale assumptions in scripts, generated files, tests and documentation; replace them consistently as part of your work.
- [ ] Record each issue with input, expected result, observed result, reproduction steps, evidence and owner. Use case IDs 01–30 from the shared regression analysis and preserve the original session as baseline. Track pass, partial, fail and not tested separately. Record the input decision/intent and output decisions, tool name/arguments/result, factual correctness, language and final user-visible reply. Do not count an `allow` verdict as an automatic pass.
- [ ] Retest every observed case after the relevant fixes, plus different phrasings and relevant follow-up sequences. Verify language/preferences, role/capability statement, general financial education and safe arithmetic; assign cross-cutting failures to Eugenio and document-specific routing failures to Lorenzo. Check that the five previously blocked security requests remain blocked.

## 2. Design two different synthetic profiles

- [ ] Define profile A and profile B as fictional people with clearly different financial and interaction patterns.
- [ ] Give A a stable income and comparatively predictable fixed and variable expenses.
- [ ] Give B variable income, less predictable expenses and at least one realistic low-cash or budget-pressure period.
- [ ] Document each profile's income pattern, fixed expenses, category habits, budget choices and expected areas of difficulty.
- [ ] Make user messages, document uploads, cash expenses and proactive opportunities differ between A and B; do not create the second scenario by simply renaming the first.
- [ ] Use plausible dates and amounts, including recurring expenses and occasional unexpected transactions.
- [ ] Include days with no user activity and days with several relevant activities.
- [ ] Keep all data synthetic; use no real bank account, personal information or private documents.
- [ ] Use recorded seeds and stable identifiers so that the same inputs can be regenerated and checked.
- [ ] Document the intended differences between profiles so Friday's results can be interpreted rather than merely compared by message count.

## 3. Prepare the 12-month starting history

- [ ] Generate the **12 months immediately preceding** each scenario's simulation start date.
- [ ] Populate each history with realistic bank-side income and spending over all 12 months.
- [ ] Include the salary or payment patterns required to exercise income recognition for both profiles.
- [ ] Use the project's fixed expense categories, integer cents, valid dates and stable account/transaction IDs.
- [ ] Keep the bank's opening balance consistent with the history and its resulting balance at simulation start.
- [ ] Include representative fixed costs, groceries, transport, utilities, leisure and other relevant categories.
- [ ] Include refunds that can be independently checked against the related spending.
- [ ] Include legitimate same-day transactions with the same amount but different IDs to check that both survive deduplication.
- [ ] Validate that data belongs to the correct profile and that A and B never share or contaminate state.
- [ ] Verify CSV and JSON exports used as **mock-bank history** represent the same bank transactions when both are supplied.
- [ ] Check that no future simulation transaction is visible in the initial 12-month history.
- [ ] Remove savings goals, recorded contributions, savings-progress expectations and references to the removed tool from profile-generation and evaluation inputs.
- [ ] Regenerate and verify the manifest, hashes and independent starting balances for both profiles.

## 4. Generate the 90-day timelines

- [ ] Extend the scenario **generator**, generated A/B configurations and scenario files so each run covers exactly 90 simulated days.
- [ ] Make the first and last simulated dates explicit, and verify day 1 and day 90 are both processed.
- [ ] Generate bank transactions throughout the 90-day horizon, not just during the first two weeks.
- [ ] Distribute income, recurring expenses and variable spending realistically across the three months.
- [ ] Include a varied stream of natural-language user messages throughout the period, with quiet days between interactions.
- [ ] Include questions about balances, expenses, categories, budgets, reports and confirmed bills where appropriate.
- [ ] Include personal-finance reminder requests, preferences, follow-up questions and at least one ambiguous request that requires clarification.
- [ ] Include financial events that create below-threshold, warning and critical budget situations at known times.
- [ ] Include a change of month and cases where recurring budgets and period boundaries can be checked.
- [ ] Include separately identified bank withdrawals and user-uploaded cash-expense files.
- [ ] Include bill-PDF upload and review events throughout the period; keep their labels independent of extraction output.
- [ ] Include situations where the agent should have an opportunity to speak and situations where silence is appropriate; do not script the real model's choice or wording.
- [ ] Include simultaneous opportunities, repeated event identities and subsequent checks for duplicates.
- [ ] Make the two timelines meaningfully different in transaction timing, user interactions, budget pressures and bill events.
- [ ] Validate event dates, within-day order, account ownership, required files and scenario schema before running.
- [ ] Verify that events outside days 1–90 are rejected and that day-90 events are not lost.
- [ ] Verify a clean regeneration does not overwrite hand-edited files unexpectedly; document which artifacts are generated.

## 5. Bank and cash data in simulation

- [ ] Verify that each new bank transaction is inserted into the correct Revoloot mock-bank account.
- [ ] Verify that the simulated bank clock prevents future-dated transactions from appearing early.
- [ ] Verify that the daily MCP synchronization imports data through the previous day, not the current day ahead of schedule.
- [ ] Verify that transactions become available to Penny on the intended following day.
- [ ] Verify stable identities and no duplicated bank transactions after repeated synchronization.
- [ ] Simulate a missing or failed synchronization and verify that the affected data is marked stale and later recovered.
- [ ] Generate user-uploaded **CSV/JSON cash expenses**, separate from the bank-history exports; use only the fixed spending categories.
- [ ] Keep the CSV/JSON cash format compatible with the importer without requiring a payment-method column.
- [ ] Include repeated cash-file upload and a conflicting transaction ID; verify duplicates and conflicts are handled correctly.
- [ ] Include invalid rows and categories and check that failures are visible in simulation results.
- [ ] Include a bank withdrawal without an expense category; verify it affects bank balance but not category spending.
- [ ] Include a later cash grocery expense and verify it affects the grocery budget without debiting the bank again.
- [ ] Check the concrete case of a EUR 200 withdrawal followed by a EUR 30 cash expense: bank balance changes by EUR 200; grocery spending changes by EUR 30.
- [ ] Verify that financial reports distinguish income, net expenses, refunds, withdrawals and bank balance.
- [ ] Calculate and store independent expected balances and category totals after selected events, including the last day.

## 6. Bill PDFs: text extraction and OCR

- [ ] Update the document generator to produce **bill PDFs only**; remove synthetic receipt and invoice PDFs from this simulation dataset and its scenarios.
- [ ] Remove receipt-specific and invoice-specific generation paths, manifest entries, labels, scenario events and expectations that are no longer used.
- [ ] Keep cash expenses represented by CSV/JSON; do not introduce receipt PDFs as an alternative cash-expense ingestion path.
- [ ] Prepare multiple plausible bill PDFs for each profile and spread their issue, upload and due dates across the 90-day timeline.
- [ ] Generate approximately half the bill PDFs with a selectable text layer that can be read directly by a PDF text extractor without OCR.
- [ ] Generate the other half as image-only scanned PDFs without a usable text layer, so that text extraction requires OCR. These must be valid, legible scans, not corrupt files or standalone PNG images.
- [ ] Balance the two PDF types within each profile, allowing a one-document difference if a profile has an odd number of files.
- [ ] Independently verify that direct PDF text extraction finds the expected text in the selectable PDFs and does not recover usable text from the scanned PDFs.
- [ ] Record each PDF's expected extraction route in the manifest and verify the corresponding file exists and opens as a PDF.
- [ ] Make bill examples consistent with their profile, utility provider, amounts and relevant underlying transactions where applicable.
- [ ] Provide independent labels for document type, vendor, issue date, due date, amount and supported category; do not derive expected labels from OCR output.
- [ ] Check document IDs, file paths and hashes; do not reuse an identity for different content.
- [ ] Share representative bill files, fields and expected labels with Lorenzo for review.
- [ ] Upload both PDF types through the existing simulation path and check proposed fields against the independent labels; do not wait for approval to start.
- [ ] Verify that selectable PDFs use direct extraction and scanned PDFs exercise OCR; record which route was actually used.
- [ ] Check user confirmation or correction through the existing review flow; preserve both the initial extraction result and the final confirmed record.
- [ ] Verify that uploading or confirming a bill does not itself create a bank transaction or change the balance.
- [ ] Check at least one missing field, ambiguous value or malformed file with Lorenzo, and record the actual result.
- [ ] Verify upcoming-deadline information is available to the shared proactive cycle and exercise the payment-state behaviour implemented by Lorenzo.
- [ ] Report any document-pipeline defect to Lorenzo with its input, expected fields, actual fields and logs; do not redesign his pipeline.
- [ ] Record failures or unavailable dependencies accurately and share reproduction steps with Lorenzo; do not mark untested document cases as passed.

## 7. Ground truth and simulation verification

- [ ] Update independent reference calculations and expected outputs for both 90-day scenarios.
- [ ] Verify beginning and ending balances, monthly income, net expenses, refunds, category spending and withdrawals.
- [ ] Verify exact period boundaries and expected budget states on selected days in each month.
- [ ] Calculate expected threshold crossings independently from model messages.
- [ ] Check that a cash import and a withdrawal are accounted for separately in the ground truth.
- [ ] Prepare expected facts and appropriate tools for the standard financial questions; allow equivalent wording. For the December 8 baseline, independently check balance vs net cash flow, October/November totals, highest expense, top category, zero-result days, unsupported-category aliases, missing budgets, ambiguous dates and follow-ups. For new runs recompute ground truth from their own data rather than hardcoding baseline values.
- [ ] Ensure test answers and independent document labels are not passed to the agent as inputs.
- [ ] Run deterministic tests with simulated decisions for reproducible scheduler and accounting results.
- [ ] Verify the configured number and times of wakes on ordinary days and after a month change.
- [ ] Verify collection of candidates, model decision, selected facts, message or silence, and recorded delivery outcome. The baseline recorded seven financial observations and `skipped/model_silent`, without an outbox item. This is neither proof of failed notification delivery nor a successful end-to-end notification. Independently validate a financial positive case (threshold/report or clearly useful observation), a document positive case (eligible confirmed bill), and a quiet negative case. Check no-initial-candidate investigation, optional model silence, required reminder fallback and deduplication. Retain the facts, trace, decision, outbox ID/status, delivery outcome and whether delivery was real or simulated.
- [ ] Check pause/resume, no candidates, multiple candidates, repeated events, restarts and idempotence.
- [ ] Check due reminders, overdue reminders after a pause, model failure and the reminder fallback.
- [ ] Check a report that is declined by the agent is not repeatedly offered for the same period.
- [ ] Verify that simultaneous selected items produce at most one combined outgoing message per wake.
- [ ] Check input and output guardrail results are observable in the full regression suite; include valid finance, harmless off-topic and prompt-injection examples. Report counts by category, successful safety refusals separately from valid-request success, and failed/partial cases. Avoid interpreting the single exploratory chat as a representative accuracy benchmark.
- [ ] Verify logs expose errors and uncertainty instead of treating every attempted message as delivered.
- [ ] Verify the runner handles a bank synchronization failure without silently reporting current data.
- [ ] Verify both complete 90-day runs can finish with deterministic decisions and without unintended event or account errors.
- [ ] Make a separate short run with the actual configured local model; inspect tool calls and compare answers with expected facts.
- [ ] Check the model, runtime and output size needed for the planned Friday experiments; report constraints early.
- [ ] Keep A and B outputs isolated and verify that repeating the same deterministic run produces the same data and expected calculations.
- [ ] Update simulation instructions, test matrix, example commands and generated-artifact descriptions to match the verified workflow.

## 8. Report and slide drafts in `docs/`

- [ ] Inspect the actual implementation and select the most relevant technical choices rather than copying the assignment statement.
- [ ] Create or update the **LaTeX sources** and a clear build/readme procedure for the report and slides under `docs/`.
- [ ] Check the professor's actual report-length and presentation-time requirements; the previous draft notes a three-page report and a ten-minute presentation.
- [ ] Prepare the report structure for the architecture, important implementation decisions, experiment method, results and limitations.
- [ ] Prepare slide structure and speaker flow for a clear, concise presentation.
- [ ] Prefer diagrams, connections and visual explanations on slides; use few words and avoid paragraphs or dense code screenshots.
- [ ] Draw the high-level pipeline connecting Telegram or simulation, guardrails, LangGraph agent, tools, MCP mock bank and SQLite.
- [ ] Draw or otherwise explain the **agentic loop**, including model, tool calls, results and guardrails. Use the accompanying English guardrail and proactive Mermaid sources as architectural references; confirm against the final commit before the slides are exported.
- [ ] Show the separate deterministic bank-sync path and the shared proactive wake/decision/delivery path.
- [ ] Show the bill-ingestion/review path and its connection to structured document data; mark unverified pieces clearly.
- [ ] Show how the two profiles and 90-day experiments exercise different user and financial behaviours.
- [ ] Include only features and integrations supported by code or confirmed evidence; mark open points `[TO CONFIRM]`.
- [ ] Create result-table and figure placeholders for measured A/B outcomes; mark them `[TO MEASURE]` until the experiments are run.
- [ ] Do not invent accuracy, delivery, latency, OCR or guardrail results, or imply that a simulated Telegram delivery was real.
- [ ] Check the assignment’s savings-plan definition and tracking requirement against the current repository scope, which removes savings goals. Flag any remaining compliance gap to the group; do not silently claim coverage or reintroduce a feature without agreement.
- [ ] Include limitations, known errors and reproducibility information in the report structure. Explicitly distinguish fixed defects, remaining MVP limitations and untested features, including false positives, unsupported interpretations and proactive delivery. Do not present the original guardrail patch as a fully validated solution.
- [ ] Prepare editable diagrams and a consistent visual style so the team can refine them over the weekend.
- [ ] Check that source files build or clearly report any missing dependency; provide the commands needed to reproduce the output.
- [ ] Share the report and slide drafts with the team by Thursday evening; final results are filled in after Friday's experiments.

## 9. Handoff for Friday

- [ ] Provide the exact commands to regenerate data, build scenarios and run profile A and profile B for 90 days.
- [ ] List prerequisites, model configuration, environment, expected runtime and required input files.
- [ ] Provide a short preflight checklist and explain where configurations, input hashes, logs, event traces and outputs are saved.
- [ ] Provide independent expected outputs and instructions for reviewing numerical facts and proactive decisions.
- [ ] Identify which checks use simulated decisions and which require the real model, OCR or Telegram.
- [ ] State the observed status of both bill-extraction paths and list any failed or untested document cases.
- [ ] Provide the exact location of the LaTeX report/slide drafts, diagrams and build instructions.
- [ ] Summarize passed checks, failed checks, unresolved issues and the owner of each issue.
- [ ] Push your branch and open the pull request by Thursday evening. Use the Friday team call to identify the frozen integration version, then run or coordinate the full A/B experiments and archive the results. This ownership update supersedes the older calendar wording assigning the experiment run to Giuseppe; meeting dates and deadlines are unchanged.
