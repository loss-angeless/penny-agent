# Penny — Eugenio’s personal plan

**Agent:** Penny · **Repository:** `penny-agent`

**Role:** Financial Agent Behavior, Computation, Budget, Savings & Alerts  
**Goal:** Make the agent **actively manage** finances after the initial wizard: get bank data through MCP, calculate correct reports, check goals and thresholds and send proactive summaries.

> **Calendar and meetings:** [Shared calendar](00_Shared_Calendar.md). This note separates **independent work you can start now** from **integration after Giuseppe delivers the skeleton**.

## Current handoff

Penny now has a daily check-in scheduler and guardrails. No financial provider is registered yet. Implement deterministic calculations and an asynchronous provider returning events with `source`, stable `event_id`, and JSON-safe `facts`; use the account, date, session database and freshness information in the supplied context. Register it with Giuseppe when ready. `/checkin` controls the weekly maximum; the agent may decide not to send.

## 1. Responsibilities and boundaries

- **Giuseppe** owns SQLite, the mock bank, Telegram, the wizard, the MCP server and the agent-loop skeleton.
- **You** own **financial functions, monitoring rules, scheduled events and the agent’s financial behavior**. Do not build a second MCP server or bot.
- **Lorenzo** handles documents, OCR, extracted data and document reminders. Keep financial and document alerts separate.
- **Luca** prepares profiles, expected values and tests. Your calculations must be testable without an LLM.

## 2. What you can build now without a database, Telegram or MCP

Use local fixtures (lists of dictionaries) with the **transaction contract** agreed with Giuseppe. Build self-contained Python files; once the structure is ready, we can move them into the repository without rewriting the logic.

### A. Financial calculations — `penny/finance/calculations.py`

- [ ] `compute_expense_report(transactions, start_date, end_date)`: total expenses, income and net balance for the period.
- [ ] `group_expenses_by_category(transactions, start_date, end_date)`: amounts by category.
- [ ] `compare_periods(transactions, period_a, period_b)`: weekly or monthly comparisons (optional if time is short).
- [ ] Handle inclusive/exclusive boundaries, positive income, negative expenses, empty transactions, refunds and missing categories.
- [ ] Return **JSON-serializable data**, not text invented by the LLM. Use **integer cents**, not floats.

**Example:** expenses of −1200 and −800 cents in the same category produce `spent_cents = 2000`.

### B. Budget and allocation — `penny/finance/budgets.py`

- [ ] `propose_budget(income_cents, history, fixed_expenses)`: a deterministic proposal using stated rules, to be approved in a future dedicated flow.
- [ ] `budget_status(budgets, transactions, period)`: allocated, spent, remaining and percentage used by category.
- [ ] Keep **initial setup** (saved by Giuseppe) separate from **later monitoring** (your logic).
- [ ] Do not automatically change an approved allocation because the model suggests it.

### C. Savings — `penny/finance/savings.py`

- [ ] `savings_progress(goal, contributions, as_of_date)`: target, actual contributions, remaining gap and required pace where applicable.
- [ ] Separate **money available in the account** from **recorded savings contributions**.
- [ ] Handle invalid input and goals that cannot be reached by the deadline.

### D. Thresholds — `penny/finance/alerts.py`

- [ ] `evaluate_thresholds(budget_status, configured_thresholds, previous_alerts)`: warning and over-limit events.
- [ ] Support proposed default thresholds of 80% and 100%, configurable by the user.
- [ ] Avoid duplicate notifications for the same threshold/category/period, even after repeated account reads.
- [ ] Generate **structured events**; do not call Telegram directly.

### E. Independent unit tests

- [ ] Create minimal fixtures in `tests/fixtures_finance.py`.
- [ ] Use `pytest` to test totals, allocations, thresholds, savings and notification idempotency.
- [ ] Agree edge cases and expected results with Luca; he will also check end-to-end tests.

## 3. What to hand over to Giuseppe

Functions should take structured data and return structured results. These are **proposed interfaces, not existing APIs**:

```python
expense_report(transactions, start_date, end_date) -> dict
budget_status(budgets, transactions, month) -> list[dict]
savings_progress(goal, contributions, as_of_date) -> dict
evaluate_thresholds(status, thresholds, previous_alerts) -> list[dict]
```

Prepare `run_financial_check(...)` to combine reports, budgets, savings and alerts, returning something like:

```json
{
  "report": {"spent_cents": 45000},
  "budget_alerts": [{"category": "groceries", "level": "warning"}],
  "savings_status": [],
  "suggestions_data": []
}
```

The agent may write the message to the user, **using only numbers supplied by your tools**.

## 4. After Giuseppe’s base is ready

- [ ] Replace fixtures with reads from Penny’s synchronized ledger through the shared data access services.
- [ ] Expose read-only Python tools through Penny’s agent registry; Revoloot remains the only bank MCP server.
- [ ] Read `budgets`, `savings_goals`, `settings` and `notifications` from shared SQLite through the agreed services.
- [ ] Integrate your behavior into the **single agent loop**: user request → relevant tool → calculation → response. Do not build another LLM agent.
- [ ] Build financial checks that return structured candidate events. The shared scheduler chooses when to evaluate them and Penny may remain silent.
- [ ] Handle no new transactions and missing budgets; avoid notification spam.
- [ ] Test that MCP returns the expected database transactions and alerts fire only when they should.

**Key point:** monitoring does not change transactions; it reads the source of truth and calculates the state. Store sent alerts or savings contributions through the agreed service.

## 5. Required demo scenarios

- [ ] “How much did I spend this week?” → correct tool and total.
- [ ] “How much did I spend on groceries this month?” → correct category and period.
- [ ] “How much of my transport budget is left?” → allocation, spent and remaining.
- [ ] “How is my €3,600 goal going?” → progress based on contributions, not guesses.
- [ ] New expense crosses 80% or 100% → **one Telegram alert**.
- [ ] When Penny sends a financial report, its results match the deterministic on-demand report.

## 6. Deliverables

- [ ] `penny/finance/*.py` modules that also work without the bot.
- [ ] `pytest` tests and sample fixtures.
- [ ] Financial Python adapters/tools and event providers ready for the shared agent loop.
- [ ] A short note for Luca with rules, limits and expected results for the report.

**Outside the initial scope:** real payments, Alpaca trading, extra prediction models and arbitrary budget changes without user confirmation.
