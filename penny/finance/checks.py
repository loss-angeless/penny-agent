from datetime import date, timedelta

from penny.finance.calculations import compute_expense_report
from penny.finance.budgets import budget_status
from penny.finance.savings import savings_progress
from penny.finance.alerts import evaluate_thresholds


def run_financial_check(
    transactions,
    budgets,
    savings_goals,
    savings_contributions,
    as_of_date: str,
    settings: dict | None = None,
    previous_alerts=(),
) -> dict:
    """Combine deterministic financial calculations."""

    current = date.fromisoformat(as_of_date)
    month = current.strftime("%Y-%m")
    start = current.replace(day=1).isoformat()
    end = (current + timedelta(days=1)).isoformat()

    settings = settings or {}

    # Exclude future transactions.
    transactions = [
        tx for tx in transactions
        if tx["posted_at"] < end
    ]
    contributions = list(savings_contributions)

    report = compute_expense_report(
        transactions, start, end
    )

    statuses = budget_status(
        budgets,
        transactions,
        month,
        warning_pct=settings.get("warning_threshold_pct", 80),
        critical_pct=settings.get("critical_threshold_pct", 100),
    )

    savings = [
        savings_progress(goal, contributions, as_of_date)
        for goal in savings_goals
    ]

    alerts = evaluate_thresholds(
        statuses, settings, previous_alerts
    )

    return {
        "as_of_date": as_of_date,
        "report": report,
        "budget_status": statuses,
        "budget_alerts": alerts,
        "savings_status": savings,
        "suggestions_data": [],
    }