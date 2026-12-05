from datetime import date

from penny.finance.calculations import group_expenses_by_category


def propose_budget(
    income_cents: int,
    history: dict[str, int],
    fixed_expenses: dict[str, int],
) -> dict:
    """Propose an allocation based on monthly spending history."""

    if income_cents < 0 or any(v < 0 for v in fixed_expenses.values()):
        raise ValueError("Negative income or fixed expenses")

    allocations = dict(fixed_expenses)
    available = income_cents - sum(allocations.values())

    weights = {
        category: amount
        for category, amount in history.items()
        if category not in fixed_expenses and amount > 0
    }

    total_weight = sum(weights.values())

    if available > 0 and total_weight > 0:
        remainders = {}

        for category, weight in weights.items():
            amount, remainder = divmod(
                available * weight, total_weight
            )
            allocations[category] = amount
            remainders[category] = remainder

        # Distribute leftover cents deterministically.
        leftover = income_cents - sum(allocations.values())

        ordered = sorted(
            remainders,
            key=lambda c: (-remainders[c], c),
        )

        for category in ordered[:leftover]:
            allocations[category] += 1

    allocated = sum(allocations.values())

    return {
        "income_cents": income_cents,
        "allocations": dict(sorted(allocations.items())),
        "allocated_cents": allocated,
        "unallocated_cents": max(income_cents - allocated, 0),
        "shortfall_cents": max(allocated - income_cents, 0),
        "feasible": allocated <= income_cents,
    }


def budget_status(
    budgets: list[dict],
    transactions,
    period: str,
    *,
    warning_pct: int = 80,
    critical_pct: int = 100,
) -> list[dict]:
    """Monitor approved budgets for a YYYY-MM period."""

    if not 0 < warning_pct < critical_pct:
        raise ValueError("Invalid thresholds")

    start = date.fromisoformat(f"{period}-01")

    if start.month == 12:
        end = date(start.year + 1, 1, 1)
    else:
        end = date(start.year, start.month + 1, 1)

    spending = group_expenses_by_category(
        transactions,
        start.isoformat(),
        end.isoformat(),
    )

    results = []

    for budget in budgets:
        if budget["month"] != period:
            continue

        category = budget["category"]
        limit = budget["limit_cents"]
        spent = spending.get(category, 0)

        if limit < 0:
            raise ValueError("Negative budget limit")

        reached = [
            threshold
            for threshold in (warning_pct, critical_pct)
            if spent * 100 >= limit * threshold
        ]

        if critical_pct in reached:
            level = "critical"
        elif warning_pct in reached:
            level = "warning"
        else:
            level = "ok"

        results.append({
            "profile_id": budget["profile_id"],
            "month": period,
            "category": category,
            "limit_cents": limit,
            "spent_cents": spent,
            "remaining_cents": limit - spent,
            "used_pct": round(spent * 100 / limit, 1) if limit else None,
            "level": level,
            "thresholds_reached": reached,
        })

    return sorted(results, key=lambda row: row["category"])