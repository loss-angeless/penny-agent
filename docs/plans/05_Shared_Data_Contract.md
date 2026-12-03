# Penny — Shared data contract (v2.0 proposal)

**Agent:** Penny · **Repository:** `penny-agent`  
**For:** Giuseppe Rudi, Eugenio, Lorenzo and Luca.  
**Purpose:** Make sure all four modules exchange the same objects, field names and rules.  
**Status:** Proposed v2.0. Category codes were changed from the Italian v1.0 codes to English, and the mock bank is now a separate SQLite database. These changes need the group’s agreement before adoption. Existing datasets and databases using v1.0 need a coordinated migration; the project does not migrate them automatically.

## Proactive event interface

Production providers implement `async collect(context) -> list[dict]` and return events like `{"source": "finance", "event_id": "stable-id", "facts": {"description": "..."}}`. `source` is nonempty and cannot contain `:`. `event_id` must remain stable for the same event; the scheduler prefixes it with the source to avoid collisions. Facts must be JSON-serializable. Monetary calculations use integer cents, and providers should include formatted amounts for display.

The context supplies `account_id`, `current_date`, the Penny database path, `stale`, `last_bank_sync`, and `history_incomplete` for partial CSV imports. Providers read data and return facts; they do not send messages or mutate transactions. An empty list means no event. The production provider registry is empty until a real implementation is explicitly registered. The simulator accepts this event shape, while older scenarios without `source` remain supported. Pending delivery, retry and weekly-limit state stay in the session database.

> **This is the shared reference for data formats.** The personal plans describe *who does what*; this document defines *how data is represented*. If an illustrative example in a personal plan differs from this approved contract, the contract wins. Nobody should add mandatory columns or rename fields on their own.

## 1. Shared decisions

- **Storage:** Penny has one **SQLite** database for its ledger, settings and documents. The mock bank has a separate SQLite database and exposes banking data through MCP. PDF/image files stay on disk, with paths and hashes in Penny's database. No Neo4j, vector database or FTS5 in the MVP.
- **Test users:** profile `A` (public employee) and profile `B` (variable income). **One active profile per run**, one authorized Telegram chat; start a new simulation to change scenarios.
- **Accounts:** one account per profile, with `account_id = "A"` or `"B"` in the demo. Account and profile are separate entities even when their IDs have the same value.
- **Money:** `INTEGER` **cents** in every schema and call; `EUR` is the only currency. Never use `float` for money; convert to euros only for display in Telegram.
- **Sign:** income `> 0`, expenses `< 0`, refunds `> 0` and identified by `kind`.
- **Dates:** `YYYY-MM-DD`; month `YYYY-MM`; event timestamps in ISO 8601 with offset or `Z`. Report and budget days use **Europe/Rome**.
- **Intervals:** `[start_date, end_date)`, **start included, end excluded**. November 2026: `2026-11-01` → `2026-12-01`.
- **Missing fields:** `null` in JSON and `None` in Python; the LLM must not invent data. Date, amount and account are required for a posted transaction.
- **Official source of expenses:** Penny's `transactions` table. In bank mode it is synchronized from the mock bank through MCP; in file-import mode it is populated from the uploaded file. A PDF may contain an amount or due date, but uploading it **does not create a posted expense**.
- **Calculations:** deterministic SQL/Python, not LLM-generated text. The agent chooses tools and explains results.

## 2. Shared files already prepared

| File | Use |
|---|---|
| `penny/core/contracts.py` | Common Python types and basic transaction/document validation |
| `penny/resources/categories.json` | Category vocabulary: **identical codes** in every module |
| `simulation/datasets/profile_A.csv`, `profile_B.csv` | Synthetic transaction histories |
| `simulation/datasets/profile_A.json`, `profile_B.json` | The same histories in JSON |
| `simulation/datasets/profile_A_config.json`, `profile_B_config.json` | Synthetic profiles and settings |
| `penny/resources/schema.sql` | Starting SQLite schema with main keys and constraints |

Luca and Lorenzo share synthetic documents and labels separately in `simulation/documents/`. For real ingestion, Lorenzo must calculate `file_sha256` from the received file bytes.

## 3. Transaction contract (`transactions`)

| Field | Type | Required | Rule |
|---|---|---|---|
| `transaction_id` | `TEXT` | Yes | Unique, stable internal ID, e.g. `A_TX_0001` |
| `account_id` | `TEXT` | Yes | FK to `accounts.account_id` (`A`/`B` in the demo) |
| `posted_at` | `TEXT` | Yes | Date `YYYY-MM-DD` |
| `amount_cents` | `INTEGER` | Yes | Negative expense, positive income/refund; not zero |
| `currency` | `TEXT` | Yes | `EUR` |
| `description` | `TEXT` | Yes | Short text, also used for classification |
| `merchant` | `TEXT`, nullable | JSON key required | Merchant/payee or `null` |
| `category` | `TEXT` | Yes | Code from `penny/resources/categories.json` |
| `kind` | `TEXT` | Yes | `income`, `expense`, `refund` |
| `source` | `TEXT` | Yes | `mock_bank`, `csv`, `json`, `manual` |
| `external_id` | `TEXT`, nullable | JSON key required | Original ID, if available |

**Example:**

```json
{
  "transaction_id": "A_TX_0003",
  "account_id": "A",
  "posted_at": "2026-11-28",
  "amount_cents": -7250,
  "currency": "EUR",
  "description": "Grocery shopping",
  "merchant": "Conad",
  "category": "groceries",
  "kind": "expense",
  "source": "mock_bank",
  "external_id": "BANK_A_0003"
}
```

### Import and deduplication rules

1. CSV uses **exactly the headers** above. JSON is an array of objects with the same keys.
2. Luca generates **one canonical dataset**, then exports CSV, JSON and mock bank data from it. These are not three separate histories.
3. The stable bank identity is `(account_id, external_id)` when `external_id` is available; `transaction_id` is always unique. Importing the same file twice **does not** duplicate transactions.
4. `source` is the transaction’s **declared origin**, not the way it is read now: a mock bank transaction keeps `source = "mock_bank"` in the CSV export. The import channel (`csv`, `json`, `mock_bank`) is recorded separately in `import_batches`.
5. Without an `external_id`, do not deduplicate using only date/amount/description: two identical expenses can be legitimate. In the MVP, reject duplicate internal IDs, record the batch and request a review for suspicious collisions.
6. If a document shows an expense, Lorenzo can **link it** to an existing `transaction_id`; it is not silently added to the ledger.

**Expense calculation:** reports expose `spent_cents` as a positive amount spent. For a category: absolute expenses **minus** refunds in that category. In unusual cases the net total can be negative and must be shown correctly, not forced to zero. `income` is not an expense.

## 4. Official category vocabulary

| Code | Label | Type |
|---|---|---|
| `salary` | Salary | income |
| `other_income` | Other income | income |
| `housing` | Housing and rent | expense |
| `utilities` | Electricity, gas and water | expense |
| `groceries` | Groceries | expense |
| `transport` | Transport | expense |
| `health` | Health | expense |
| `subscriptions` | Subscriptions | expense |
| `leisure` | Leisure | expense |
| `shopping` | Shopping | expense |
| `other` | Other | expense |

- Luca generates transactions **only** with these codes.
- Lorenzo classifies with the same vocabulary; uncertain categories stay `other` and the user may correct them.
- Eugenio applies budgets only to `expense` categories.
- Giuseppe validates codes at import and loads them into `categories`.
- A `refund` keeps the original expense category, for example `groceries`.

## 5. Database tables and data ownership

The executable reference schema is `penny/resources/schema.sql`.

| Table | Main fields | Functional owner |
|---|---|---|
| `profiles` | `profile_id`, `name`, `employment_type`, `expected_monthly_income_cents` | Giuseppe (schema), Luca (data) |
| `accounts` | `account_id`, `profile_id`, `opening_balance_cents`, `currency` | Giuseppe |
| `transactions` | Fields from section 3 | Giuseppe (storage), Luca (dataset), Eugenio (reads) |
| `categories` | `category`, `label`, `type` | Giuseppe (seed), Lorenzo (classification) |
| `settings` | `profile_id`, `telegram_chat_id`, `report_frequency_days`, `warning_threshold_pct`, `critical_threshold_pct`, `notifications_enabled` | Giuseppe (wizard), Eugenio (use) |
| `budgets` | `budget_id`, `profile_id`, `month`, `category`, `limit_cents` | Giuseppe (wizard/storage), Eugenio (monitoring) |
| `savings_goals` | `goal_id`, `profile_id`, `name`, `target_cents`, `deadline` | Giuseppe (wizard), Eugenio (tracking) |
| `savings_contributions` | `contribution_id`, `goal_id`, `date`, `amount_cents` | Eugenio |
| `documents` | Extracted metadata, original file, amount and due date, linked transaction | Lorenzo (values), Giuseppe (storage) |
| `document_fields` | `field_id`, `document_id`, `field_name`, `field_value`, `confidence` | Lorenzo (optional extra fields) |
| `notifications` | `notification_id`, `profile_id`, `event_key`, `type`, `payload_json`, `created_at`, `sent_at` | Eugenio/Lorenzo (events), Giuseppe (sending) |
| `import_batches` | `batch_id`, `account_id`, `channel`, `file_sha256`, `imported_at`, `status` | Giuseppe |

**Multi-user simplification:** the dataset has two profiles, but **only one is loaded and linked to the authorized Telegram chat at a time**. No multi-user authentication or parallel notifications.

### 5.1 Balance

`opening_balance_cents` is the balance **immediately before the first date in the loaded history**. The current balance is:

```text
balance_cents = opening_balance_cents + SUM(transactions.amount_cents)
```

Do not manually update another balance during import or reporting. Do not count salary twice when it appears in both CSV and the mock bank.

### 5.2 Budgets and thresholds

- `budgets.month` is `YYYY-MM`; there is one allocation per `(profile_id, month, category)`.
- The wizard proposes/accepts `limit_cents`. Eugenio compares net spending with the allocation without changing the limit automatically.
- Default thresholds: `warning_threshold_pct = 80`, `critical_threshold_pct = 100`; configurable in the wizard.
- `event_key` must include profile, month, category and threshold, e.g. `A:2026-11:groceries:80`, so each poll does not repeat the notification.

### 5.3 Savings

- The target is `savings_goals.target_cents`.
- Money **actually declared as saved** is in `savings_contributions`; `progress_cents = SUM(contributions.amount_cents)`.
- Planning €250 per month does not mean it has been saved. Contributions are **virtual** and do not change the bank account in the MVP.

### 5.4 Documents

For each PDF/photo Lorenzo returns a `documents` record with at least:

| Field | Type | Meaning |
|---|---|---|
| `document_id` | TEXT | Stable ID, e.g. `A_DOC_001` |
| `profile_id` | TEXT | `A`/`B` |
| `document_type` | TEXT | `bill`, `receipt`, `invoice`, `contract`, `unknown` |
| `service_type` | TEXT, nullable | For bills: `gas`, `electricity`, `water` or `null` |
| `vendor` | TEXT, nullable | Vendor/merchant |
| `amount_cents` | INTEGER, nullable | **Positive** document amount, not a bank transaction |
| `issue_date` | TEXT, nullable | Document date |
| `due_date` | TEXT, nullable | Due date |
| `category` | TEXT, nullable | Canonical category |
| `file_path` | TEXT | Path to original file |
| `file_sha256` | TEXT | Content hash for deduplication |
| `linked_transaction_id` | TEXT, nullable | Optional link to a posted expense |
| `status` | TEXT | `pending_review`, `confirmed`, `rejected` |

Extraction is **a proposal to validate** when amount, due date or vendor is uncertain. For questions like “latest gas bill”, query `document_type`, `service_type` and `issue_date`; embeddings are not needed. Semantic questions about long contract clauses are **not** reliably covered by the MVP.

Luca generates the ledger and history manifest; Lorenzo generates synthetic documents consistent with that manifest. A €96 bill must not show €99 in the test document.

## 6. APIs and responses between modules

Use **Python functions taking and returning validated dictionaries / `contracts.py` objects**, independent of Telegram or the LLM. These names are proposed integration interfaces:

| Owner | API / function | Input → output |
|---|---|---|
| Giuseppe | `get_transactions(account_id, start_date, end_date, category=None)` | Filters → canonical transaction list |
| Giuseppe | `get_balance(account_id)` | Account → `{"account_id": "A", "balance_cents": 438350, "currency": "EUR"}` on the sample fixture |
| Giuseppe | `get_account_info(account_id)` | Account → structured account data |
| Giuseppe | `import_transactions(account_id, rows, channel)` | Rows → `{"imported": N, "skipped_duplicates": M, "errors": [...]}` |
| Eugenio | `compute_expense_report(transactions, start_date, end_date)` | Transactions → totals in cents |
| Eugenio | `budget_status(budgets, transactions, month)` | Limits and transactions → spent, remaining, percentage |
| Eugenio | `savings_progress(goal, contributions, as_of_date)` | Goal and contributions → progress and gap |
| Eugenio | `evaluate_thresholds(status, thresholds, previous_alerts)` | Status → structured event list |
| Lorenzo | `extract_document(file_path, profile_id)` | PDF/image → extracted document / `pending_review` |
| Lorenzo | `get_document_info(profile_id, document_type=None, service_type=None)` | Filter → matching documents |
| Lorenzo | `get_upcoming_document_deadlines(profile_id, start_date, end_date)` | Period → documents due |
| Luca | `generate_profiles(seed)` / `expected_results(...)` | Reproducible fixtures → dataset and expected results |

**MCP tools:** Giuseppe owns the single server, with at least `get_balance`, `get_transactions` and `get_account_info`. He later integrates Eugenio’s and Lorenzo’s functions as extra tools. The agent does not read all tables directly in the prompt; it chooses the right tools (*agentic knowledge retrieval*).

**Scheduler:** Eugenio and Lorenzo produce structured reports/events; **only Giuseppe’s Telegram dispatcher** sends notifications. Do not duplicate schedulers or alert messages.

## 7. Rules for Luca’s two scenarios

- Generate **12 months identical across access methods**: suggested period `2025-12-01` inclusive → `2026-12-01` exclusive.
- For `A`, use regular salary and predictable costs; for `B`, variable income and at least one month with a critical threshold. Use `random.seed(...)` for reproducibility.
- Export `profile_A.csv/.json` and `profile_B.csv/.json` from one canonical list. Mock bank data must be **the same**.
- Prepare some **separate future events** to inject after startup for alerts and updates; do not accidentally add them to the initial history.
- Prepare independent ground truth for balance, period/category totals, budgets, savings and alerts.
- Run the A and B scenarios in separate simulations.

## 8. Minimum shared contract tests

- [ ] JSON and CSV have the same IDs, amounts and categories for a transaction.
- [ ] Importing the same dataset twice adds no duplicates.
- [ ] An expense of `-7250` cents counts as **€72.50** spent, not `-€72.50` in the report.
- [ ] A positive `refund` is not confused with salary.
- [ ] Total budget matches agreed allocations; the LLM does not invent the remainder.
- [ ] A savings goal without contributions has zero progress.
- [ ] Uploading a €96 bill does not change `get_balance`.
- [ ] `get_document_info(..., service_type="gas")` does not return the electricity bill as the latest gas bill.
- [ ] A second poll of the same account does not duplicate already emitted notifications.
- [ ] Resetting from profile A to B does not mix results.

## 9. Contract changes

1. **Giuseppe** shares the proposed contract with the group before the final generators start.
2. Eugenio, Lorenzo and Luca check that their modules produce/consume the datasets and the contract.
3. New **optional** fields may be proposed, but must not break existing structures.
4. Renaming a field, changing its type or changing amount signs requires explicit agreement, a version update, migration and tests.
5. Every approved change updates `05_Shared_Data_Contract.md`, `penny/core/contracts.py`, `penny/resources/schema.sql` and affected datasets in the same commit.

**Practical decision:** share this contract and the examples with the group first. Giuseppe’s SQLite structure implements the contract; it does not redefine it unilaterally after the others have written their modules.
