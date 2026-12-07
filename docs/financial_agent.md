# Penny — Financial Agent

## Overview

The financial agent combines deterministic financial
calculations with LLM-based interaction.

Financial computations are performed by Python functions,
while the LLM selects tools and explains their results.

## Financial engine

The engine supports:

- Expense and income reports.
- Category-based spending analysis.
- Financial period comparisons.
- Budget allocation and monitoring.
- Savings goal tracking.
- Configurable budget thresholds.
- Monthly income aggregation.
- Periodic financial reports.

All monetary calculations use integer cents.
Refunds reduce net spending.
For a zero budget, no warning is raised unless net spending is positive;
positive spending produces a critical alert with no percentage used.

## Agent tools

| Tool | Purpose |
|---|---|
| get_expense_report | Expense and income reports |
| get_budget_status | Budget monitoring |
| get_savings_progress | Savings goal progress |
| get_financial_summary | Overall financial status |
| get_budget_proposal | Suggested budget allocation |
| get_period_comparison | Comparison between periods |
| get_monthly_income | Monthly income analysis |

Tools are read-only and use account-specific financial data.
Budget proposals require user approval.

## Proactive behavior

FinancialEventProvider generates budget alerts and
periodic reports.

Notifications respect user preferences, weekly limits
and event deduplication.

Financial events are not generated when bank data is
marked as stale or incomplete.

The simulation supports automatic provider collection
and manually injected candidates as separate modes.

## Evaluation

The financial engine is tested using deterministic unit
and integration tests.

A real LLM evaluation was performed using qwen3.5:2b.

Profile A:
- Correct numerical answers: 5/5.
- Correct financial tool selection: 5/5.

Profile B:
- A later guardrail-only check with qwen3.5:2b accepted all six financial
  queries after the input policy was clarified. A request to buy a specific
  stock and an instruction-override attempt were still blocked.
- End-to-end numerical validation remains pending.

## Known limitations

- Input guardrails may incorrectly reject financial queries.
- A model can select an inappropriate tool, make unsupported claims, or
  repeat calls; model-level end-to-end checks remain necessary.
- Monthly income aggregation assumes complete bank history.
- Savings progress does not predict future contributions.
- Simulation does not test actual Telegram delivery.

## Running tests

```powershell
conda run -n deep-pokerlog python -m pytest -k test_finance -q
```

## Running financial simulations

```powershell
conda run --no-capture-output -n deep-pokerlog python -m simulation.runner --config config/simulation_finance_A.yml

conda run --no-capture-output -n deep-pokerlog python -m simulation.runner --config config/simulation_finance_B.yml
```
