
from datetime import date, timedelta

from langchain_core.tools import tool

from penny.agent.bank_tools import money
from penny.bank.sync import sync_transactions
from penny.finance.repository import FinancialRepository
from penny.finance.calculations import (
    compute_expense_report,
    compare_periods,
    monthly_income,
)
from penny.finance.budgets import budget_status, propose_budget
from penny.finance.savings import savings_progress


def finance_tools(db, session, account_id, clock, stale=None):
    """Return read-only financial tools bound to one account."""

    repo = FinancialRepository(db, account_id)
    currency = db.get_account_info(account_id)["currency"]

    async def refresh():
        if session is not None:
            await sync_transactions(
                session, db, account_id, clock["date"]
            )

    def format_result(value):
        """Add monetary displays without removing canonical cents."""

        if isinstance(value, list):
            return [format_result(item) for item in value]

        if not isinstance(value, dict):
            return value

        result = {}

        for key, item in value.items():
            result[key] = format_result(item)

            if key.endswith("_cents") and isinstance(item, int):
                result[key[:-6] + "_display"] = money(
                    item, currency
                )

            if key in ("spent_by_category", "income_by_category"):
                result[key + "_display"] = {
                    category: money(amount, currency)
                    for category, amount in item.items()
                }

        return result

    def response(result):
        result = format_result(result)

        if stale:
            result["data_warning"] = stale

        return result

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

        if category is not None:
            category = category.strip().lower()

        await refresh()

        start = date.fromisoformat(start_date)
        end = min(
            date.fromisoformat(end_date),
            clock["date"],
        )

        exclusive_end = (end + timedelta(days=1)).isoformat()

        try:
            rows = (
                repo.get_transactions(
                    start_date, exclusive_end, category
                )
                if start <= end else []
            )

        except ValueError as exc:
            if not str(exc).startswith("Unknown category:"):
                raise

            return response({
                "error": "unsupported_category",
                "category": category,
                "message": str(exc),
            })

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

        await refresh()

        month = month or clock["date"].strftime("%Y-%m")
        start = date.fromisoformat(f"{month}-01")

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

        settings = repo.get_settings()

        statuses = budget_status(
            repo.get_budgets(month),
            rows,
            month,
            warning_pct=settings["warning_threshold_pct"],
            critical_pct=settings["critical_threshold_pct"],
        )

        if category is not None:
            statuses = [
                row for row in statuses
                if row["category"] == category
            ]

        return response({"budget_status": statuses})

    @tool
    async def get_savings_progress(
        goal_id: str | None = None,
    ) -> dict:
        """Get savings progress from recorded contributions.
        Omit goal_id to retrieve all savings goals.
        required_daily_display is the future daily contribution
        needed to reach the deadline, not a historical average.
        This tool does not determine whether a goal is on track.
        """

        goals = repo.get_savings_goals()
        contributions = repo.get_savings_contributions()

        if goal_id is not None:
            goals = [
                goal for goal in goals
                if goal["goal_id"] == goal_id
            ]

        return response({
            "savings_status": [
                {
                    "goal_id": goal["goal_id"],
                    **savings_progress(
                        goal,
                        contributions,
                        clock["date"].isoformat(),
                    ),
                }
                for goal in goals
            ]
        })

    @tool
    async def get_financial_summary() -> dict:
        """Get the current monthly report, budgets and savings."""

        await refresh()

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

        start = date.fromisoformat(history_start)
        end = min(
            date.fromisoformat(history_end),
            clock["date"],
        )

        if start > end:
            raise ValueError("Invalid history period")

        await refresh()

        exclusive_end = (end + timedelta(days=1)).isoformat()

        rows = repo.get_transactions(
            start.isoformat(), exclusive_end
        )

        report = compute_expense_report(
            rows, start.isoformat(), exclusive_end
        )

        proposal = propose_budget(
            income_cents,
            report["spent_by_category"],
            fixed_expenses,
        )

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

        await refresh()

        rows = repo.get_transactions(
            min(a[0], b[0]),
            max(a[1], b[1]),
        )

        result = compare_periods(rows, a, b)

        result["category_deltas_display"] = {
            category: money(amount, currency)
            for category, amount in result["category_deltas"].items()
        }

        return response(result)

    @tool
    async def get_monthly_income(
        start_month: str,
        end_month: str,
    ) -> dict:
        """Compare monthly income and identify the lowest-income months.
        Both months are inclusive, in YYYY-MM format.
        Only completed months are supported.
        """

        try:
            start = date.fromisoformat(f"{start_month}-01")
            last = date.fromisoformat(f"{end_month}-01")
        except ValueError:
            return response({
                "error": "invalid_month_range",
                "message": "Months must use YYYY-MM format.",
            })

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

        await refresh()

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

    return [
        get_expense_report,
        get_budget_status,
        get_savings_progress,
        get_financial_summary,
        get_budget_proposal,
        get_period_comparison,
        get_monthly_income,
    ]
