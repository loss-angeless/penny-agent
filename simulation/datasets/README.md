# Simulation datasets

Profile data is stored here. Luca and Lorenzo share agreed synthetic documents and labels separately in `simulation/documents/`, which is ignored by Git. Keep documents consistent with the transaction history. These are test inputs, not real financial documents. See `simulation/README.md` for the scenario and label formats.

## Profile A/B data (generated, do not edit by hand)

Every file below comes from `python -m simulation.generate_profiles` (seed `20261201`) and `python -m simulation.reference_outputs`. The same seed gives byte-identical files; hashes are in `profiles_manifest.json` and a test fails if a file is edited by hand.

| File | Content | Used by |
|---|---|---|
| `profile_A.csv` / `.json`, `profile_B.csv` / `.json` | 12-month history, **the same rows** in both formats | Mock bank, CSV/JSON import, Finance |
| `profile_A_config.json`, `profile_B_config.json` | Profile, account, settings, monthly budgets and proactive preferences | Scenarios, Finance |
| `cash_A.csv`, `cash_B.csv` | Synthetic cash expenses used after the bank withdrawal | Scenarios |
| `demo_events_A.*`, `demo_events_B.*` | Three December 2026 transactions to inject **after** startup, in order | Alert demo |
| `document_candidates.json` | Every bill in the history with amount, issue date, due date, billing period and linked `transaction_id` | Lorenzo's synthetic PDFs and labels |
| `profiles_manifest.json` | Seed, versions, period, counts, sha256 of each file | Everyone |
| `expected_results.json` | Ground truth: balances, totals by month/week/category, budgets, alerts and demo steps | Tests and report |
| `llm_questions_expected.json` | The 23 questions in `simulation/llm_questions.json` with their expected facts | Agent evaluation |
| `documents_manifest.json` | The 7 synthetic documents written by `python -m simulation.generate_documents` to `simulation/documents/`: file, labels, linked transaction, review flag, PDF hash | Scenarios, Lorenzo, document evaluation |

### Assumptions

- All data is **made up**: no real accounts and no real personal data. Merchants and clients are fictional or generic.
- One **virtual bank account** per profile; the scenarios also include a withdrawal and a separate CSV expense in cash.
- History from `2025-12-01` (included) to `2026-12-01` (excluded), which matches the default `start_date` and `history_months: 12` of the simulation config. Amounts are integer cents: expenses negative, income and refunds positive.
- `source = "mock_bank"` on every row, CSV and JSON included: it is the declared origin, not the import channel.
- IDs are sequential by date: `A_TX_0001`… with `external_id` `BANK_A_0001`… Demo events use a reserved block (`A_TX_9001`…), so they never clash with the history.
- Bills are paid on their due date: `due_date = posted_at`, issued 20 days earlier.
- Budgets only cover variable categories (`groceries`, `transport`, `leisure`, `shopping`), for every history month and for December 2026. A budget equal to a fixed cost such as rent would be "critical" every month.

**Profile A — Public employee.** Fixed €2,000 salary on the 27th, 13th-month salary in December, tax refund in July. Regular fixed costs (€650 rent, subscriptions) and seasonal bimonthly/quarterly bills. The budget is raised in advance for August (holiday) and December (gifts). No month goes over 100%; a few 80% warnings. Unexpected dentist bill in April. It contains a return (February → March), a supermarket refund and **two identical coffees on the same day**, which are legitimate and must not be deduplicated.

**Profile B — Variable-income worker.** Freelancer paid through 1–3 invoices a month, with lean months in January and August. F24 taxes in June and November, quarterly accountant. Car insurance in February and a car repair in August make the transport budget **critical** (February and August), and groceries are critical in August too. Six months end with more money out than in, but the account is never overdrawn.
