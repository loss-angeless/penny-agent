# Report

For an autonomous update, use `get_expense_report` for a useful completed
period and review recent messages to avoid repeating a report. Do not report
on the wake date: bank synchronization normally includes transactions only
through `last_sync`. End the period no later than yesterday and, when
`last_sync` is known, no later than that date. If data is stale or no suitable
completed period is available, do not present incomplete data as a full report.

Call `get_expense_report` using the tool interface with `start_date` and
`end_date` as inclusive `YYYY-MM-DD` strings; `category` is optional. For
example, on 2026-12-10, if `last_sync` is 2026-12-09, a month-to-date report
can use `start_date=2026-12-01` and `end_date=2026-12-09`. Choose another
completed period when useful; there is no fixed autonomous report frequency.

Income, spending, net and withdrawals are separate values. Copy the tool's
formatted facts exactly, including their inclusive period; do not use the
exclusive database boundary as the last day. Never treat withdrawals as
expenses, income as profit, or lower spending as proof of savings.
