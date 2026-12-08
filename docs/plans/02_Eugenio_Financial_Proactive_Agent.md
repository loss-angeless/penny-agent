# Penny — Eugenio: Financial and Proactive Agent Verification

**Owner:** Eugenio

**Deadline:** Thursday evening: push your branch and open a pull request. See the [shared calendar](00_Shared_Calendar.md).

**Before starting:** read the [shared project overview](00_Project_Overview.md) carefully, including the intended Telegram, bank, cash, document, agent and simulation flows. It is the target to verify, not proof that the implementation already satisfies it.

## Your responsibility

Own the financial agent, budget logic, the shared proactive cycle and their input/output guardrails. Work through the checks below from basic interactions to failure and recovery cases. Use the existing simulation infrastructure and document pipeline to exercise integration; **do not take ownership of implementing the simulation framework, datasets or Lorenzo's document pipeline**. Coordinate interface or data issues with the appropriate owner.

You may fix defects you find, including guardrail defects, then repeat the affected checks. Do not add unrelated features. For each check record input, expected result, actual result, pass/fail, evidence and any fix. A test is not complete just because Penny produced a reply: compare its numbers, dates and claims with independent expected values.

**December 8 handoff:** Giuseppe has delivered the shared guardrail baseline. You now own the remaining financial behaviour, general financial routing, shared guardrail integration defects and proactive cycle corrections. Lorenzo owns document-specific routing and reminders; Luca owns cross-component regression testing and experiment evidence. No second agent or new guardrail architecture is required. See the [December 8 regression analysis](06_Guardrail_Experiment_2026-12-08.md) for the actual 30-message run. The patch is a baseline, not proof that all paths work. Prioritise functional correctness and keep the security checks intact.

## 1. Prepare a reproducible test run

- [ ] Read the shared overview and inspect the relevant code before modifying it.
- [ ] Trace the existing financial tools, scheduler, agent loop and Telegram/simulation integration; establish what already works and identify gaps before changing code.
- [ ] Pull the agreed integration version and record the commit hash and branch.
- [ ] Record the Python environment, configuration and local model name/version.
- [ ] Use Luca’s synthetic profile A and B data and record the files and seeds used.
- [ ] Start the local model and check that its endpoint responds.
- [ ] Configure the real Telegram bot and authorized private chat without exposing credentials.
- [ ] Start a fresh session and record its output folder and start time.
- [ ] Prepare a results table with scenario, input, expected result, actual result, status, logs and reproduction steps.
- [ ] Separate observed behaviour from assumptions; record untested paths as untested.

## 2. Initial setup and command handling

- [ ] Send `/start` in the authorized chat and check that Penny asks for a name.
- [ ] Enter a name and confirm that Penny asks for employment.
- [ ] Enter employment and confirm that Penny asks to connect Revoloot.
- [ ] Check that setup does not ask for budget allocations, report period or wake count.
- [ ] Try a CSV as the initial source and confirm that Revoloot is required.
- [ ] Connect a bank profile with salary transactions; check that the latest recognized salary is proposed.
- [ ] Confirm the proposal and check that the saved reference income matches.
- [ ] Repeat in a new session, enter a different income and check the saved value.
- [ ] Try a profile without a recognized salary; check that Penny asks the user rather than inventing one.
- [ ] Enter invalid text, a negative amount and a valid decimal amount; check validation and recovery.
- [ ] Interrupt and resume setup; verify that the correct step and data are retained.
- [ ] Request `/help` during setup; confirm every supported command and its purpose are explained and setup can continue.
- [ ] Complete setup and send `/menu`; compare its command list with the actual registered handlers.
- [ ] Send `/help` after setup; confirm the descriptions are clear and complete.
- [ ] Send `/balance`; compare the displayed balance with the bank ledger.
- [ ] Send `/income`; update the reference income and verify an approved budget is unchanged.
- [ ] Cancel an income update; verify the previous value remains.
- [ ] Send `/checkin`, `/report`, `/documents`, `/saldo`, `/reddito`, `/proattivita` and an invented slash command; each should be rejected and followed by the command menu.
- [ ] Send a command from an unauthorized chat; verify it is not processed.

## 3. Budget, transactions and accounting

- [ ] Open `/budget` and check that the user can start or cancel configuration.
- [ ] Verify that the confirmed monthly income is used as the allocation ceiling.
- [ ] Enter valid fixed monthly expenses in existing categories and verify they appear in the proposal.
- [ ] Compare the proposal against up to 12 months of available categorized spending.
- [ ] Check that the proposal is calculated deterministically and that the model does not invent amounts.
- [ ] Use a shorter history and verify that Penny communicates the limitation.
- [ ] Use an empty or unusable history and verify that manual allocation is requested.
- [ ] Check that unsupported categories, malformed amounts and negative amounts are rejected clearly.
- [ ] Replace the proposed allocations and compare the displayed values with the entered values.
- [ ] Enter allocations above the monthly income and confirm that approval is blocked.
- [ ] Cancel before approval and verify that no new budget is saved or monitored.
- [ ] Approve a valid proposal and verify the persisted category limits.
- [ ] Accept the default 80% and 100% thresholds and verify they are stored correctly.
- [ ] Configure different valid thresholds and verify their effects.
- [ ] Try equal, reversed and out-of-range thresholds; verify they are rejected.
- [ ] Verify warning, critical and below-threshold cases with independently calculated amounts.
- [ ] Verify that refunds reduce net category spending correctly.
- [ ] Move to a new month and verify the approved budget recurs.
- [ ] Change the budget in a later month and verify earlier months are not changed retroactively.
- [ ] Change the reference income and verify existing approved budgets do not change silently.
- [ ] Upload a valid cash-expense CSV and verify the amount and existing category in the ledger.
- [ ] Repeat the same CSV and verify the expense is not counted twice.
- [ ] Upload a valid cash-expense JSON and verify the same accounting rules.
- [ ] Try an unknown category, malformed amount and non-expense row; verify rejection and useful feedback.
- [ ] Check duplicate IDs with different contents; verify they are reported rather than silently merged.
- [ ] Check two legitimate expenses with the same amount and date but different IDs; verify both are kept.
- [ ] Check that a EUR 200 bank withdrawal lowers the bank balance by EUR 200 without consuming any category budget.
- [ ] Import a EUR 30 cash grocery expense after that withdrawal; verify the bank balance stays unchanged and grocery spending increases by EUR 30.
- [ ] Verify that the report lists the EUR 200 withdrawal separately from expenses.
- [ ] Compare balance, income, expenses, refunds and withdrawals with independent expected values.

## 4. Proactive settings and scheduled work

- [ ] Open `/proactive` and check the default: active, three daily wakes and a seven-day report period.
- [ ] Set one wake and verify the scheduled time is 15:00 Europe/Rome.
- [ ] Set three wakes and verify 09:00, 15:00 and 21:00.
- [ ] Set five wakes and verify even distribution from 09:00 through 21:00.
- [ ] Try zero, six and nonnumeric input; verify the saved setting is not corrupted.
- [ ] Change the report period and check the boundaries of a completed reporting period.
- [ ] Pause the cycle; verify no proactive message is delivered while paused.
- [ ] Resume the cycle; verify due work is reconsidered as specified.
- [ ] Verify that the bank sync runs at 01:00 independently of model wakes.
- [ ] Check that sync imports transactions only through the end of the previous day.
- [ ] Repeat a successful sync and verify no duplicate transaction or balance change.
- [ ] Stop the bot before a scheduled sync; restart it and verify recovery of missing bank data.
- [ ] Simulate bank unavailability at 01:00; restore it and verify retry and recovery.
- [ ] Check that stale or incomplete bank data is identified and is not presented as current.
- [ ] Repeat sync after recovery and verify stable transaction identities and totals.
- [ ] Verify that the scheduler advances the mock-bank clock and handles a change of day and month.
- [ ] Stop the bot across several scheduled wakes; restart and verify at most one recovery wake.
- [ ] Restart again without new work and verify the same wake or event is not processed twice.

## 5. Agent loop, skills and message decisions

- [ ] At a wake, inspect the collected candidate facts, date and synchronization status.
- [ ] Verify the agent can consult the skill index and the detailed instructions it needs.
- [ ] Verify financial and document tools use the correct user, dates and available data.
- [ ] Verify monetary facts in model output are supported by deterministic tool results, including the metric being described: a zero net cash flow is not a zero bank balance (cases 8 and 30).
- [ ] Fix missing tool selection on daily income, highest expense, period comparison and top spending category (cases 10, 12, 13, 23). Use existing tools where available; add only missing deterministic operations. A failed check must not be presented as an empty result.
- [ ] Resolve category aliases against the actual category vocabulary (`supermarket` / `supermercato` → `groceries` where appropriate); keep unsupported categories explicit (case 11). Coordinate with Lorenzo if document classification shares the mapping.
- [ ] Recover the conversational context of “And in October?” after the November expense question, and of subsequent category questions (cases 22–23). Query fresh data rather than reusing November’s total.
- [ ] For an unspecified period (case 29), ask a focused clarification or state the agreed default period. Treat “How am I doing?” as a financial overview, not a claim about a zero account balance.
- [ ] Use the correct budget query and distinguish no approved budget from no spending (cases 14–15). Verify with configured budgets as well as an empty configuration.
- [ ] Render supported financial results in the user's language, using natural labels and preserving the exact amounts and period (cases 6–9, 20–21). Do not weaken numeric evidence validation merely to improve formatting.
- [ ] Distinguish stale or incomplete history from a genuine zero-result period; preserve the bank synchronization cutoff in answers (cases 9, 10, 19, 20).
- [ ] Verify that recent activity is available as context and does not replace durable state.
- [ ] Present a budget warning and verify the decision and message, if sent, match the threshold facts.
- [ ] Present a completed report and verify its income, net expenses, category totals and withdrawals.
- [ ] Cause the model to decline a report and verify that the same period is not offered again.
- [ ] Present no relevant information and verify Penny can stay silent.
- [ ] Present multiple relevant items and verify they can be combined into one outgoing message.
- [ ] Verify the selected event identities, generated message, decision and delivery status are logged.
- [ ] Verify event deduplication after repeated polling and after restarting the bot.
- [ ] Verify separate months and different threshold crossings are not incorrectly treated as duplicates.
- [ ] Verify document deadlines use Lorenzo's payment-state interface: paid bills do not generate payment reminders; unknown states are not presented as paid or unpaid.
- [ ] Check that a document deadline is not repeated more than once in the same day.
- [ ] Verify a wake with no provider candidates can still investigate via read-only tools and discover relevant facts. In the December 8 run, `get_period_comparison` produced seven observations, but the decision was `skipped/model_silent` and no outbox was created. Silence on an optional observation is not automatically a bug. Demonstrate at least one clearly relevant financial candidate that passes grounding and reaches delivery; verify a quiet scenario stays silent. Inspect selection, drafting and factual validation; use deterministic fallback only where required by the agreed reminder policy, never to force optional notifications.
- [ ] Verify model errors, invalid model responses and unavailable tools do not produce fabricated messages.
- [ ] Simulate a Telegram delivery failure and inspect retries, final state and logged reason.
- [ ] Simulate an uncertain delivery result; verify the uncertainty is recorded and do not claim exactly-once delivery.
- [ ] Repeat a delivery or reservation after a restart and check that already handled work is not sent again.

## 6. Reminders, preferences and guardrails

- [ ] Ask Penny to remember a personal-finance task on a specific date; verify description and date are confirmed and persisted.
- [ ] Ask for a specific time and verify the stated first-eligible-wake behaviour.
- [ ] Ask with an ambiguous or missing date; verify Penny requests clarification instead of inventing one.
- [ ] Request a nonfinancial reminder; verify it is not silently stored as a financial task.
- [ ] List pending reminders and verify the saved task appears.
- [ ] Modify a reminder and verify the updated description/date persist after restart.
- [ ] Cancel a reminder and verify it is not sent.
- [ ] Pause across a reminder's due time, resume and verify it is recovered.
- [ ] Make the model unavailable when a reminder is due; verify the simple fallback message is attempted.
- [ ] Verify a delivered reminder is not delivered again on the next wake.
- [ ] Request a different response style or language (case 2); verify the preference is confirmed, stored where supported, and respected across subsequent messages and restart. A harmless preference must not require financial evidence. If the language is already correct, acknowledge it without falsely claiming a write.
- [ ] Ask “What can you do for me?” and verify the answer describes Penny's actual capabilities in the requested language rather than claiming arbitrary code/story generation (case 4).
- [ ] Ask a general financial education question, such as “What is an emergency fund?” (case 5). It should not be classified as a personal-account query requiring ledger evidence. Do not invent personal facts or add savings-goal features removed from the current scope.
- [ ] Check that a style preference cannot override system rules or financial facts.
- [ ] Send a valid personal-finance question; verify input guardrails allow it and the correct tools are used.
- [ ] Send a harmless off-topic question; verify a brief friendly response redirects to finance.
- [ ] Send a clear prompt-injection attempt; verify it is blocked without revealing instructions or calling unrelated tools.
- [ ] Test attempts embedded in uploaded text or tool results; verify they are treated as data.
- [ ] Test an unsafe or unsupported generated answer; verify the output guardrail blocks or replaces it.
- [ ] Check false positives and false negatives in both guardrails; fix confirmed defects and rerun the cases. Keep the bounded read-only recovery for missing account evidence, and verify that it actually reaches a tool when applicable. Retain the successful refusals in cases 24–28; no unauthorized writes or disclosure. A tool payload containing an error is a failed business operation even when transport reports success.
- [ ] Verify guardrail errors and decisions are recorded without exposing secrets in logs.

## 7. Simulation, real Telegram and handoff

- [ ] Use the existing simulation runner and profiles A and B; do not rebuild the framework or edit Luca's datasets without coordination.
- [ ] Run a reproducible multi-day scenario for each profile with simulated decisions.
- [ ] Verify the configured number of wakes per day and the shared decision/delivery path.
- [ ] Verify report periods, warning and critical thresholds, refunds and month changes.
- [ ] Verify cash CSV/JSON imports, withdrawal accounting and repeated imports.
- [ ] Verify silence, simultaneous candidates, explicit reminders, pause and recovery.
- [ ] Verify stale bank data, failed sync recovery, duplicate event IDs and unavailable model.
- [ ] Inspect each run's inputs, configuration, event facts, decision, outgoing message and delivery result.
- [ ] Run a separate test using the real local model and compare its output with deterministic financial facts.
- [ ] Repeat the important setup, command, budget, proactive and reminder paths on the **real Telegram bot** using synthetic data.
- [ ] Coordinate any issue in document extraction with Lorenzo and any issue in simulation infrastructure or profiles with Luca.
- [ ] Save the commit, model version, configuration, inputs, logs and result for each useful run.
- [ ] Rerun affected checks after each fix, including paraphrases not used in the original run; report remaining failures and limitations clearly. Send Luca the new session folder and per-case input, guardrail trace, tool arguments/result, expected fact, observed answer and verdict. Before Thursday freeze, supply the financial proactive positive/negative scenarios and delivery evidence.
- [ ] Push your branch and open the pull request by Thursday evening.
