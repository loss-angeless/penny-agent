from collections import defaultdict
from typing import Iterable


def compute_expense_report(
    transactions: Iterable[dict],
    start_date: str,
    end_date: str
) -> dict:
    """Compute financial totals for the period [start_date, end_date)."""

    # Monetary values are stored as integer cents.
    income = spent = withdrawals = count = 0

    # Missing dictionary keys are automatically initialized to zero.
    spent_by_category = defaultdict(int)
    income_by_category = defaultdict(int)

    for tx in transactions:

        # Include the starting date and exclude the ending date.
        if not start_date <= tx["posted_at"] < end_date:
            continue

        amount = tx["amount_cents"]
        kind = tx["kind"]
        count += 1

        # Income increases the total available money.
        if kind == "income":
            category = tx.get("category") or "other_income"
            income += amount
            income_by_category[category] += amount

        # Expenses are negative and refunds are positive.
        # Subtracting both produces the correct net spending.
        elif kind in ("expense", "refund"):
            category = tx.get("category") or "other"
            spent -= amount
            spent_by_category[category] -= amount

        # Track cash withdrawals separately from spending.
        elif kind == "withdrawal":
            withdrawals -= amount

        else:
            raise ValueError(f"Unknown transaction kind: {kind}")

    # Return structured results rather than natural-language text.
    return {
        "start": start_date,
        "end": end_date,
        "transaction_count": count,
        "income_cents": income,
        "spent_cents": spent,
        "withdrawals_cents": withdrawals,
        "net_cents": income - spent,
        "spent_by_category": dict(sorted(spent_by_category.items())),
        "income_by_category": dict(sorted(income_by_category.items())),
    }


def group_expenses_by_category(
    transactions: Iterable[dict],
    start_date: str,
    end_date: str
) -> dict[str, int]:
    """Return net spending grouped by category."""

    report = compute_expense_report(
        transactions, start_date, end_date
    )

    return report["spent_by_category"]

def compare_periods(
    transactions: Iterable[dict],
    period_a: tuple[str, str],
    period_b: tuple[str, str]
) -> dict:
    """Compare two periods, calculating changes from A to B."""

    transactions = list(transactions)

    a = compute_expense_report(transactions, *period_a)
    b = compute_expense_report(transactions, *period_b)

    categories = sorted(
        a["spent_by_category"].keys()
        | b["spent_by_category"].keys()
    )

    return {
        "period_a": a,
        "period_b": b,
        "income_delta_cents": b["income_cents"] - a["income_cents"],
        "spent_delta_cents": b["spent_cents"] - a["spent_cents"],
        "net_delta_cents": b["net_cents"] - a["net_cents"],
        "category_deltas": {
            c: b["spent_by_category"].get(c, 0)
            - a["spent_by_category"].get(c, 0)
            for c in categories
        },
    }

def monthly_income(
    transactions: Iterable[dict],
    start_month: str,
    end_month: str,
) -> dict:
    """Aggregate income across an inclusive range of months."""

    from datetime import date

    current = date.fromisoformat(f"{start_month}-01")
    end = date.fromisoformat(f"{end_month}-01")

    if current > end:
        raise ValueError("Invalid month range")

    totals = {}

    while current <= end:
        totals[current.strftime("%Y-%m")] = 0

        if current == end:
            break

        if current.month == 12:
            current = date(current.year + 1, 1, 1)
        else:
            current = date(current.year, current.month + 1, 1)

    for tx in transactions:
        month = tx["posted_at"][:7]

        if tx["kind"] == "income" and month in totals:
            totals[month] += tx["amount_cents"]

    minimum = min(totals.values())

    return {
        "income_by_month": totals,
        "lowest_income_cents": minimum,
        "lowest_income_months": [
            month for month, amount in totals.items()
            if amount == minimum
        ],
        "total_income_cents": sum(totals.values()),
    }
