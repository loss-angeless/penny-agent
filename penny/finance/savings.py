from datetime import date
from typing import Iterable


def savings_progress(
    goal: dict,
    contributions: Iterable[dict],
    as_of_date: str,
) -> dict:
    """Calculate savings progress from recorded contributions."""

    target = goal["target_cents"]

    if target <= 0:
        raise ValueError("Target must be positive")

    current = date.fromisoformat(as_of_date)
    deadline = date.fromisoformat(goal["deadline"])

    mine = [
        c for c in contributions
        if c["goal_id"] == goal["goal_id"]
        and date.fromisoformat(c["date"]) <= current
    ]

    progress = sum(c["amount_cents"] for c in mine)
    remaining = max(target - progress, 0)
    days_left = max((deadline - current).days, 0)

    if remaining == 0:
        status = "completed"
        daily_required = 0
    elif days_left == 0:
        status = "deadline_reached"
        daily_required = None
    else:
        status = "in_progress"
        daily_required = (remaining + days_left - 1) // days_left

    return {
        "name": goal["name"],
        "target_cents": target,
        "progress_cents": progress,
        "remaining_cents": remaining,
        "progress_pct": round(progress * 100 / target, 1),
        "contributions_count": len(mine),
        "deadline": goal["deadline"],
        "as_of_date": as_of_date,
        "days_remaining": days_left,
        "required_daily_cents": daily_required,
        "status": status,
    }