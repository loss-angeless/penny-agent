# Simulation datasets

Profile data for the two 90-day scenarios. The bill PDFs and their labels are written to `simulation/documents/`, which is ignored by Git: regenerate them on every machine with `python -m simulation.generate_documents`. Everything here is synthetic test data, not real financial data. See `simulation/README.md` for the scenario format and the commands.

## Files (generated, do not edit by hand)

Every file below comes from `python -m simulation.generate_profiles` (seed `20261201`), `python -m simulation.generate_documents` and `python -m simulation.reference_outputs`. The same seed gives byte-identical files; hashes are in `profiles_manifest.json` and a test fails if a file is edited by hand.

| File | Content | Used by |
|---|---|---|
| `profile_A.csv` / `.json`, `profile_B.csv` / `.json` | 12-month bank history before the simulation, **the same rows** in both formats | Mock bank at startup |
| `timeline_A.csv` / `.json`, `timeline_B.csv` / `.json` | 90 days of bank transactions (2026-12-01 to 2027-02-28), including cash withdrawals; each one is added to the bank on its own day | Scenarios |
| `profile_A_config.json`, `profile_B_config.json` | Profile, account, settings, monthly budgets, proactive settings and the simulation period | Scenarios, Finance |
| `cash/cash_<X>_<n>.csv` / `.json` | Cash expenses the user uploads during the run (no payment-method column) | Scenarios |
| `cash_uploads.json` | Which cash file each profile uploads on which simulated day | Scenarios, ground truth |
| `document_candidates.json` | Every bill of history and timeline: amount, issue date, due date, billing period, linked `transaction_id` | Bill PDFs |
| `documents_manifest.json` | The bill PDFs: file, extraction route (`text`, `ocr`, `invalid`), special case, upload day, labels, linked transaction, hash | Scenarios, Lorenzo, document evaluation |
| `profiles_manifest.json` | Seed, versions, periods, counts, sha256 of each file | Everyone |
| `expected_results.json` | Ground truth: history totals, and for the 90 days daily balances, checkpoints, monthly totals with cash and withdrawals, budget levels, threshold days, cash import results, wakes and reminders | Tests, `check_run`, report |
| `llm_questions_expected.json` | The questions in `simulation/llm_questions.json` with their expected facts | Agent evaluation |

## Conventions

- All data is **made up**: no real accounts and no real personal data. Merchants and clients are fictional or generic.
- One **virtual bank account** per profile. Amounts are integer cents: expenses and withdrawals negative, income and refunds positive. Spending categories are the fixed ones in `penny/resources/categories.json`.
- History from `2025-12-01` (included) to `2026-12-01` (excluded), the 12 months before day 1. The timeline uses a separate random stream, so changing it never changes the history.
- `source = "mock_bank"` on every bank row, CSV and JSON included. IDs are sequential by date: `A_TX_0001`… for the history and `A_TX_9001`… for the timeline, with `external_id` `BANK_A_…`. Cash rows use `A_CASH_0001`…
- A withdrawal (`kind = withdrawal`, no category) lowers the bank balance and is not spending. A cash expense counts as spending and towards the budget but never changes the bank balance.
- Bills are paid by direct debit on their due date (`due_date = posted_at`), issued 20 days earlier. A bill upload never creates a transaction.
- Budgets cover the variable categories (`groceries`, `transport`, `leisure`, `shopping`). During the simulation the approved budget recurs unchanged, as in Penny, so the three simulated months have the same limits.

## Profiles

**Profile A — Public employee.** Fixed €2,000 salary on the 27th, 13th-month salary in December, regular fixed costs (€650 rent, bus pass, subscriptions) and bimonthly or quarterly bills. Predictable spending: in the history no budget goes over 100%. During the simulation, Christmas gifts push **shopping** to critical and the Christmas dinner pushes **groceries** to critical in December; groceries reach the warning level again in January; February stays below 80%. It includes a €200 withdrawal on 14 December followed by a €30 cash grocery expense (the overview example), a jacket bought and returned in the January sales, two identical coffees on the same day (legitimate, not duplicates), a Valentine's dinner and a second withdrawal in February. A has few cash expenses, one repeated upload and one file with an ID conflict. Its user sets a reminder and a response preference, switches to five wakes a day and a 14-day report, and makes one ambiguous and one non-financial reminder request.

**Profile B — Variable-income worker.** Freelancer paid through 1–3 invoices a month: a good December, a **lean January** (€755 in, more out than in) and a recovery in February. Room rent, phone, work software, a quarterly accountant and fuel for the car. During the simulation, a winter tyre change makes **transport** critical in December while groceries and shopping reach the warning level; the annual car insurance makes transport critical again in February. B uses cash more often: three withdrawals, a repeated cash file, a file with invalid rows (unknown category, zero amount) and a file rejected because it contains income. Its user asks for short answers and sets a reminder, then pauses proactive messages for five days around the reminder's due date.

The two timelines differ in transaction timing, budget pressures, cash habits, bills and user messages; `simulation/scenario_plan.json` lists each profile's commands and outages.
