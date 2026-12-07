from typing import Iterable


def reached_thresholds(spent: int, limit: int, warning: int, critical: int) -> list[int]:
    """For a zero budget, only positive net spending is over budget."""
    if limit < 0:
        raise ValueError("Negative budget limit")
    if limit == 0:
        return [critical] if spent > 0 else []
    return [threshold for threshold in (warning, critical)
            if spent * 100 >= limit * threshold]


def evaluate_thresholds(
    budget_status: Iterable[dict],
    configured_thresholds: dict | None = None,
    previous_alerts: Iterable[str] = (),
) -> list[dict]:
    """Generate structured events for thresholds not yet notified."""

    settings = configured_thresholds or {}

    warning = settings.get("warning_threshold_pct", 80)
    critical = settings.get("critical_threshold_pct", 100)

    if not 0 < warning < critical:
        raise ValueError("Invalid thresholds")

    seen = set(previous_alerts)
    events = []

    for row in budget_status:
        spent = row["spent_cents"]
        limit = row["limit_cents"]

        reached = reached_thresholds(spent, limit, warning, critical)
        for threshold, level in (
            (warning, "warning"),
            (critical, "critical"),
        ):
            if threshold not in reached:
                continue

            event_id = (
                f"{row['profile_id']}:{row['month']}:"
                f"{row['category']}:{threshold}"
            )

            if event_id in seen:
                continue

            events.append({
                "source": "finance",
                "event_id": event_id,
                "facts": {
                    "profile_id": row["profile_id"],
                    "month": row["month"],
                    "category": row["category"],
                    "threshold_pct": threshold,
                    "level": level,
                    "limit_cents": limit,
                    "spent_cents": spent,
                    "remaining_cents": limit - spent,
                    "used_pct": (
                        round(spent * 100 / limit, 1)
                        if limit else None
                    ),
                },
            })

            seen.add(event_id)

    return events
