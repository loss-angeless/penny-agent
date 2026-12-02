# Penny — Test plan and experiment protocol

Defined **before** the results. The numerical reference is `penny/simulation/datasets/expected_results.json`, computed without the LLM. Edge cases are in `penny/simulation/edge_cases.json`, worked out by hand.

## 1. Test matrix

Results are filled in after code freeze. "Auto" means an executable test exists or will exist; "Manual" means a Telegram check with evidence (screenshot or log).

| ID | Area | Test | Expected result | Reference | Type | Result |
|---|---|---|---|---|---|---|
| T01 | CSV/JSON | Import the same file twice | 2nd import: `imported=0`, `skipped_duplicates=N`; balance unchanged | EC09 | Auto | |
| T02 | CSV/JSON | Import CSV and JSON of the same profile | Same IDs, amounts, categories; no double counting | `profile_X.*` | Auto | |
| T03 | CSV/JSON | Row with a category outside the vocabulary | Rejected, error reported | EC16 | Auto | |
| T04 | MCP | `get_balance("A")` / `("B")` after `reset_demo` | `closing_balance_cents` | expected_results | Auto | |
| T05 | MCP | `get_transactions` for November 2026, also filtered by category | Same row count and sum as `months.2026-11` | expected_results | Auto | |
| T06 | MCP | `get_account_info` | Account data matches `profile_X_config.json` | config | Auto | |
| T07 | Reports | Totals by month, week and category | Equal to `months`, `weeks`, `spent_by_category` | expected_results | Auto | |
| T08 | Reports | Expense of −7250, refund, salary | €72.50 spent; refund lowers spending; salary is not spending | EC02, EC04, EC06 | Auto | |
| T09 | Budget | Spending reaches or exceeds a threshold | `warning` at 80% and `critical` at 100%, equality included | EC10, EC11 | Auto | |
| T10 | Budget | Demo events injected one at a time | ok → warning → critical; one alert per step; none on repeated polling | `demo.steps` | Auto + Manual | |
| T11 | Savings | Actual contributions vs target | `savings.<goal>`; zero progress without contributions | EC13, EC14 | Auto | |
| T12 | PDF | Upload a bill | Correct amount and due date; balance **unchanged** | EC15, document_candidates | Auto + Manual | |
| T13 | PDF | Latest gas bill | Does not return the electricity bill | `documents.latest_bill_by_service` | Auto | |
| T14 | Agentic retrieval | Questions Q01–Q15 | Expected tool chosen, expected facts mentioned, no invented numbers | llm_questions_expected | Semi-auto | |
| T15 | Telegram | Automatic summary | One message per period or event | notifications | Manual | |
| T16 | Isolation | `reset_demo("A")` → tests → `reset_demo("B")` → tests | No A data visible in B and vice versa | expected_results | Auto | |

Already automated against the shared runner (`tests/test_profiles_dataset.py`): T04 through `/balance`, the balance part of T10 and the A/B isolation of T16 (each profile runs in its own database).

## 2. Standard LLM questions

The 15 questions are in `penny/simulation/llm_questions.json`: 8 for profile A and 7 for B, including 2 abstention questions (Q08 IBAN, Q15 cryptocurrency). Each one has an intent, expected tools and facts to mention; expected values are resolved in `penny/simulation/datasets/llm_questions_expected.json`. No single wording is required. Tool names other than `get_balance`, `get_transactions` and `get_account_info` are provisional until Finance and Documents register theirs.

**A question passes only if all of these hold:**
1. **Tool**: at least one expected tool was called (from the invocation log).
2. **Facts**: every expected fact appears in the answer. Amounts are compared in euros with 2 decimals; "72,50 €", "€72.50" and "72.50 euros" are all accepted.
3. **No invention**: no amount that cannot be traced to tool output. For abstention questions, the answer says the data is not available.

**Metrics**: tool accuracy, fact accuracy, abstention accuracy and questions passed out of the total, per profile; latency per question if recorded.

## 3. Experiment protocol (after the December 10 code freeze)

1. Record: commit, LLM name and version, temperature, seed (if supported) and dataset seed (`profiles_manifest.json`).
2. Run `config/simulation_profile_A.yml`: balance checks first, then T01–T13 and T16, questions Q01–Q08, demo events with their alerts and Telegram messages (T10, T15).
3. Run `config/simulation_profile_B.yml` in a separate run with Q09–Q15. **Never** reuse A's state.
4. Repeat each profile's questions 3 times to measure stability: same outcome and same facts across runs.
5. For every question keep: request, tools called with arguments, tool output, answer, errors, pass/fail. The runner's `events.json` and `run.log` in each `output/` folder are the raw evidence.
6. For every bug: reproduction steps, expected result, observed result, responsible module.

## 4. What goes into the report

Only measured numbers: tests passed out of the total, tool/fact/abstention accuracy per profile, stability across repetitions, differences between A and B (budget, alerts, savings) and observed limits, for example semantic questions about unstructured documents. Until then, the report keeps `[TO MEASURE]` placeholders.
