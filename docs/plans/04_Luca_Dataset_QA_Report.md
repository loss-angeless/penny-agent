# Penny — Luca’s personal plan

**Agent:** Penny · **Repository:** `penny-agent`

**Role:** Synthetic Data, QA, Experiments, Report & Slides  
**Goal:** Build reproducible test data for two profiles, define correctness **before** the code is complete and produce final results and documentation from the frozen version.

> **Full calendar:** [Shared calendar](00_Shared_Calendar.md). This note separates work you can do **now** from work that depends on final integration.

## Current handoff

Keep using isolated A/B simulations and independent expected results. Include check-in candidates with `source`, `event_id`, and `facts`; test no events, multiple candidates, weekly limits, repeated IDs, stale data and guardrail decisions. Telegram retries can duplicate an uncertain message; record the result honestly. Document extraction and real financial providers remain to be integrated.

## 1. Your work starts now, not after code freeze

- [x] Design **two fictional financial profiles** that are different but realistic.
- [x] Generate about **12 months of transactions** per profile, with consistent IDs and amounts.
- [x] Export the same data for the mock bank and as **CSV/JSON** for import tests.
- [ ] Prepare tests and **ground truth** independent of the LLM’s answers.
- [ ] Work with Lorenzo on consistent synthetic documents.
- [ ] Run simulations, measure correctness and stability, and collect evidence.
- [ ] Write the official report (maximum three pages), slides (10-minute slot), demo instructions and final ZIP.

**You do not need to:** build MCP, Telegram or the LLM; invent report results before running experiments.

## 2. What you can prepare now in separate files

### A. Two profiles — `simulation/generate_profiles.py`

**Profile A — Public employee:** fairly stable recurring income, fixed expenses, predictable budgets and regular savings.  
**Profile B — Variable-income worker:** less regular income, low-cash months, higher risk of crossing thresholds and more difficulty saving.

- [ ] Use `random.seed(...)` so every generated dataset is reproducible.
- [ ] Include important events: salary/payments, rent, groceries, transport, utilities, leisure and unexpected expenses.
- [ ] Create 12 months of data and some separate **new demo events** that can be added later to trigger an alert.
- [ ] Use stable IDs and amounts in cents (negative expenses / positive income).
- [ ] Create a dataset README with explicit assumptions: every transaction goes through one virtual account, no cash and no real accounts.

**Files that can be delivered before the final schema:** `profile_A.json`, `profile_B.json`, `profile_A.csv`, `profile_B.csv`, `profiles_manifest.json`.

### B. Expected results — `simulation/reference_outputs.py`

- [ ] Calculate balances, period income/expenses and category totals **independently**.
- [ ] Prepare budgets, savings goals and threshold examples with known expected results.
- [ ] Prepare success and edge cases: no transactions, duplicate transaction, refund, date outside the period and new expense above a threshold.
- [ ] Save `expected_results.json` and document **how** it was calculated.
- [ ] Suggest numerical test cases to Eugenio.

### C. Test matrix and experiment protocol — `simulation/test_plan.md`

Define at least these checks **before** seeing the results:

| Area | Test | Expected result |
|---|---|---|
| CSV/JSON | Import the same files twice | No double counting |
| MCP | `get_balance`, `get_transactions`, `get_account_info` | Data matches the ledger |
| Reports | Weekly/monthly and category totals | Match the ground truth |
| Budget | Expense reaches or exceeds a threshold | Correct status/alert |
| Savings | Actual contributions vs target | Correct progress |
| PDF | Upload a bill | Correct amount/due date, unchanged balance |
| Agentic retrieval | Ask about a balance or bill | Select the right tool |
| Telegram | Proactive check-in | No message without an event; respect the weekly limit and record retries |

Also prepare standard LLM questions (for example 10–15 across both profiles), with *intent*, *expected tool* and *facts to mention*, without requiring one exact wording.

### D. Early report preparation

The professor asks for a **maximum three-page report** about technologies, key decisions and results; **do not repeat the assignment description**. Slides must fit in **10 minutes**.

You can write an early **draft with clear placeholders**, not invented results:

1. **Architecture and harness:** Telegram, instruct LLM ≤10B, MCP, SQLite, tool-calling loop and two ingestion paths.
2. **Decisions and method:** why a mock bank and structured knowledge, why no vector DB/RAG, deterministic calculations and two artificial scenarios.
3. **Results and limits:** tables to fill after December 11, errors found and limits of retrieval on unstructured documents.

Add an architecture diagram and use `[TO MEASURE]` where accuracy, passed tests and any measured latency will go.

You can also draft the slide outline and a short demo script, without inventing screenshots or results.

## 3. What depends on Giuseppe’s base

- [ ] Adapt CSV/JSON files to the **canonical format** and mock bank loader.
- [ ] Run A and B in **separate simulations**, without mixing profiles.
- [ ] Agree a PDF/receipt manifest with Lorenzo that matches the transactions and create expected answers.
- [ ] Turn planned checks into automated tests or repeatable scripts against SQLite, MCP and the bot.
- [ ] Record bugs with reproduction steps, expected result, observed result and responsible module.

## 4. Only on the complete, frozen version

- [ ] Run end-to-end tests with profile A and then B, resetting state between them.
- [ ] Run the question matrix with the **same model version, seed/configuration where possible and data**.
- [ ] Save requests, called tools, outputs, errors, correctness outcomes and passed/total test counts.
- [ ] Record differences between profiles, especially budget, alerts and savings.
- [ ] Fill report tables and figures only after measuring; describe observed limitations.
- [ ] Include technical input from Giuseppe, Eugenio and Lorenzo; finish the slides, demo rehearsal and ZIP.

## 5. What to request from the others

| From | Ask for |
|---|---|
| Giuseppe | Final schema, startup/reset guide, LLM version, MCP contracts and harness description |
| Eugenio | Reporting, budget, savings and alert rules; unit tests and error cases |
| Lorenzo | Document manifest, extraction examples, supported formats and OCR error cases |

## 6. Done when

- [ ] Reproducible A/B dataset with a seed and instructions.
- [ ] Expected outputs calculated independently of the LLM.
- [ ] Test matrix with pass/fail results, evidence and documented failures.
- [ ] Separate, repeatable profile runs without contamination.
- [ ] Report **≤3 pages** and slides for **10 minutes**, focused on technologies, decisions and actual results.
- [ ] Verified ZIP with documented code and report.

**Note:** the official deadline is December 14, 2026 at 14:00, but experimental and documentation work ends earlier, as shown in the calendar.

## 7. Time-based simulation

- [ ] Prepare a YAML scenario for each profile with user actions and external events on specific simulated days. Write same-day events in the order they happen; do not script Penny's tool choices or answers.
- [ ] Work with Lorenzo on synthetic PDFs/images and JSON labels in `simulation/documents/`. The labels contain the correct fields and must be independent of OCR output.
- [ ] Mark document events with `review: true` when the simulated user should check and correct the proposal. Agree the fields and review flow with Lorenzo and Giuseppe.
- [ ] Run scenarios, keep the initial extraction results as well as later corrections, compare expected and observed behavior, and document failures and improvements.
- [ ] Include days without user actions, document questions after upload and a separate real Telegram test.

See `simulation/README.md` for the event format and current implementation limits.
