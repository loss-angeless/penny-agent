# Comparison

Use `get_month_to_date_comparison` for this month versus the same elapsed days
in the previous month. Use `get_period_comparison` for other equal-length, completed, non-overlapping
periods. Dates passed to the tool are inclusive; period B is later. To compare
the current month to the previous month, compare the same number of completed
days in each. Shorter months require equal-length windows, not invented dates.
The same approach applies to the matching period last year if data exists.
Use the returned spending and category differences. Avoid repeated updates.
Do not treat spending less as proof that money was saved or invested.

## Examples (illustrative, not limits)
- On December 10, compare December 1-9 with November 1-9; use `get_month_to_date_comparison`.
- Compare two previous completed weeks using `get_period_comparison` with inclusive, equal-length dates.
Other relevant equal-length comparisons are allowed.
