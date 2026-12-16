
from datetime import date, timedelta

from langchain_core.tools import tool

from penny.agent.tools.bank_tools import money
from penny.finance.repository import FinancialRepository
from penny.finance.calculations import (
    compute_expense_report,
    compare_periods,
    monthly_income,
)
from penny.finance.budgets.budgets import budget_status, propose_budget


def finance_tools(db, session, account_id, clock, stale=None):
    """Return read-only financial tools bound to one account."""

    # These tool closures share account-scoped data and the supplied real or simulated clock.
    repo = FinancialRepository(db, account_id)
    currency = db.get_account_info(account_id)["currency"]

    def format_result(value):
        """Add monetary displays without removing canonical cents."""

        # Recursively format nested records while preserving their original values.
        if isinstance(value, list):
            return [format_result(item) for item in value]

        if not isinstance(value, dict):
            return value

        result = {}

        for key, item in value.items():
            result[key] = format_result(item)

            # Supply display strings so the LLM does not have to convert cents itself.
            if key.endswith("_cents") and isinstance(item, int):
                result[key[:-6] + "_display"] = money(
                    item, currency
                )

            # Category maps contain monetary amounts too, but their keys are category names.
            if key in ("spent_by_category", "income_by_category"):
                result[key + "_display"] = {
                    category: money(amount, currency)
                    for category, amount in item.items()
                }

        return result

    def response(result):
        result = format_result(result)

        # Expose stale-data warnings alongside the requested facts.
        if stale:
            result["data_warning"] = stale

        return result

    # The tool decorator exposes the signature, types and docstring to LangChain.
    @tool
    async def get_expense_report(
        start_date: str,
        end_date: str,
        category: str | None = None,
    ) -> dict:
        """Calculate total spending, income and net balance.
        Use this tool for all spending totals, including daily,
        weekly, monthly and per-category spending.
        Do not use get_transactions to calculate totals.
        Both dates are inclusive, in YYYY-MM-DD format.
        Category is optional.
        Unsupported categories return a structured error.
        """

        # Normalize category spelling before querying the repository.
        if category is not None:
            category = category.strip().lower()


        # The user-facing end date is inclusive; never retrieve data after the supplied clock.
        start = date.fromisoformat(start_date)
        end = min(
            date.fromisoformat(end_date),
            clock["date"],
        )

        # Convert to the half-open interval expected by the database and calculations.
        exclusive_end = (end + timedelta(days=1)).isoformat()

        try:
            # An entirely future or reversed range produces no rows here.
            rows = (
                repo.get_transactions(
                    start_date, exclusive_end, category
                )
                if start <= end else []
            )

        except ValueError as exc:
            # Handle unsupported categories explicitly without hiding unrelated database errors.
            if not str(exc).startswith("Unknown category:"):
                raise

            return response({
                "error": "unsupported_category",
                "category": category,
                "message": str(exc),
            })

        # All actual arithmetic is delegated to the deterministic financial engine.
        return response(compute_expense_report(
            rows, start_date, exclusive_end
        ))

    @tool
    async def get_budget_status(
        month: str | None = None,
        category: str | None = None,
    ) -> dict:
        """Get allocated, spent and remaining budget.
        Month format: YYYY-MM. Defaults to the current month.
        Optionally filter by category.
        An empty budget_status means no matching budget exists,
        not that the remaining budget is zero.
        """

        if category is not None:
            category = category.strip().lower()


        # If no month is specified, use the session clock rather than the system date.
        month = month or clock["date"].strftime("%Y-%m")
        start = date.fromisoformat(f"{month}-01")

        # Clip the month to the current date and handle the year boundary.
        end = min(
            clock["date"] + timedelta(days=1),
            date(start.year + 1, 1, 1)
            if start.month == 12
            else date(start.year, start.month + 1, 1),
        )

        rows = (
            repo.get_transactions(
                start.isoformat(), end.isoformat()
            )
            if start < end else []
        )

        # Use the configured thresholds instead of inventing thresholds from the model.
        settings = repo.get_settings()

        statuses = budget_status(
            repo.get_budgets(month),
            rows,
            month,
            warning_pct=settings["warning_threshold_pct"],
            critical_pct=settings["critical_threshold_pct"],
        )

        # Filter the calculated status by category only when requested.
        if category is not None:
            statuses = [
                row for row in statuses
                if row["category"] == category
            ]

        return response({"budget_status": statuses, "month": month, "category": category})

    @tool
    async def get_financial_summary() -> dict:
        """Get the current monthly report and budgets."""


        # Reuse the repository orchestration for month-to-date aggregates.
        return response(
            repo.financial_check(clock["date"].isoformat())
        )

    @tool
    async def get_budget_proposal(
        income_cents: int,
        history_start: str,
        history_end: str,
        fixed_expenses: dict[str, int],
    ) -> dict:
        """Propose a budget without saving it.
        Income and fixed expenses must be in integer cents.
        Use user-provided or tool-provided amounts only.
        History dates are inclusive, in YYYY-MM-DD format.
        """

        # Validate and clip the requested historical window.
        start = date.fromisoformat(history_start)
        end = min(
            date.fromisoformat(history_end),
            clock["date"],
        )

        if start > end:
            raise ValueError("Invalid history period")


        exclusive_end = (end + timedelta(days=1)).isoformat()

        rows = repo.get_transactions(
            start.isoformat(), exclusive_end
        )

        # Base discretionary weights on actual categorized spending, not on model estimates.
        report = compute_expense_report(
            rows, start.isoformat(), exclusive_end
        )

        proposal = propose_budget(
            income_cents,
            report["spent_by_category"],
            fixed_expenses,
        )

# A proposal does not persist allocations; approval belongs to the user dialog.

        proposal["requires_approval"] = True
        proposal["allocations_display"] = {
            category: money(amount, currency)
            for category, amount in proposal["allocations"].items()
        }

        return response(proposal)

    @tool
    async def get_period_comparison(
        start_a: str,
        end_a: str,
        start_b: str,
        end_b: str,
    ) -> dict:
        """Compare two financial periods.
        All dates are inclusive, in YYYY-MM-DD format.
        Changes are calculated as period B minus period A.
        """

        # Normalize both user-facing inclusive ranges using the same clock.
        def period(start_date, end_date):
            start = date.fromisoformat(start_date)
            end = min(
                date.fromisoformat(end_date),
                clock["date"],
            )

            if start > end:
                raise ValueError("Invalid comparison period")

            return (
                start.isoformat(),
                (end + timedelta(days=1)).isoformat(),
            )

        a = period(start_a, end_a)
        b = period(start_b, end_b)


        # Fetch their combined date range once; compare_periods filters each period separately.
        rows = repo.get_transactions(
            min(a[0], b[0]),
            max(a[1], b[1]),
        )

        # Expose structured differences and canonical text amounts.
        result = compare_periods(rows, a, b)

        result["category_deltas_display"] = {
            category: money(amount, currency)
            for category, amount in result["category_deltas"].items()
        }

        return response(result)

    @tool
    async def get_month_to_date_comparison() -> dict:
        """Compare completed days of this month with the same number in the previous month.

        Uses yesterday as the latest day and shortens both periods if the previous month
        has fewer days. No current-month comparison is available on the first day.
        """
        # Compare only completed days, excluding today to avoid partial-day bias.
        current_start = clock['date'].replace(day=1)
        last_completed = clock['date'] - timedelta(days=1)
        if last_completed < current_start:
            return response({'error': 'no_completed_days'})
        previous_end = current_start - timedelta(days=1)
        previous_start = previous_end.replace(day=1)
        # Shorten both windows to the length available in the shorter month.
        day_count = min((last_completed - current_start).days + 1, previous_end.day)
        end_a = previous_start + timedelta(days=day_count - 1)
        end_b = current_start + timedelta(days=day_count - 1)
        # Reuse the existing registered comparison tool with equal-length date windows.
        return await get_period_comparison.ainvoke({'start_a': previous_start.isoformat(), 'end_a': end_a.isoformat(),
                                                    'start_b': current_start.isoformat(), 'end_b': end_b.isoformat()})

    @tool
    async def get_monthly_income(
        start_month: str,
        end_month: str,
    ) -> dict:
        """Compare monthly income and identify the lowest-income months.
        Both months are inclusive, in YYYY-MM format.
        Only completed months are supported.
        """

        # Parse month names into dates and return structured errors for invalid input.
        try:
            start = date.fromisoformat(f"{start_month}-01")
            last = date.fromisoformat(f"{end_month}-01")
        except ValueError:
            return response({
                "error": "invalid_month_range",
                "message": "Months must use YYYY-MM format.",
            })

        # The incomplete current month cannot be compared fairly against completed months.
        if start > last or last >= clock["date"].replace(day=1):
            return response({
                "error": "invalid_month_range",
                "message": "Only ordered, completed months are supported.",
            })

        end = (
            date(last.year + 1, 1, 1)
            if last.month == 12
            else date(last.year, last.month + 1, 1)
        )


        # Fetch the entire completed-month interval before grouping income.
        rows = repo.get_transactions(
            start.isoformat(), end.isoformat()
        )

        result = monthly_income(
            rows, start_month, end_month
        )

        # A single month's minimum is not evidence about any other month.
        if start == last:
            result.pop("lowest_income_cents")
            result.pop("lowest_income_months")

        result["income_by_month_display"] = {
            month: money(amount, currency)
            for month, amount in result["income_by_month"].items()
        }

        return response(result)

    # Return the allowed read-only financial operations for binding to the agent.
    return [
        get_expense_report,
        get_budget_status,
        get_financial_summary,
        get_budget_proposal,
        get_period_comparison,
        get_month_to_date_comparison,
        get_monthly_income,
    ]
