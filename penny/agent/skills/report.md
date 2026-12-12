# Report

Use `get_expense_report` for a completed period. Income, net spending and
withdrawals are separate amounts. Copy monetary display values exactly.
Do not treat withdrawals as expenses or calculate amounts in the model.
Check the recent history for an existing report. Use the inclusive last
day supplied by Penny, never the exclusive database boundary or wake date.
Choose a completed period appropriate to the user's data and recent checks;
there is no fixed autonomous report frequency. Do not treat income as profit.

## Examples (illustrative, not limits)
- Summarize yesterday with `get_expense_report`, keeping income, expenses and withdrawals distinct.
- Summarize this month including today, clearly stating that today and the bank data may be incomplete.
Choose other periods when useful; do not infer savings from spending totals.
