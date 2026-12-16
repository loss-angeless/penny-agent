from typing import Iterable


def reached_thresholds(spent: int, limit: int, warning: int, critical: int) -> list[int]:
    """For a zero budget, only positive net spending is over budget."""
    if limit < 0:
        raise ValueError("Negative budget limit")
    # Special case: no division by zero, and only positive net spending exceeds a zero limit.
    if limit == 0:
        return [critical] if spent > 0 else []
    # Cross-multiply instead of using a rounded ratio; equality triggers the threshold.
    return [threshold for threshold in (warning, critical)
            if spent * 100 >= limit * threshold]


def evaluate_thresholds(
    budget_status: Iterable[dict],
    configured_thresholds: dict | None = None,
    previous_alerts: Iterable[str] = (),
) -> list[dict]:
    """Generate structured events for thresholds not yet notified."""

    # Use defaults only when the corresponding preference is absent.
    settings = configured_thresholds or {}

    warning = settings.get("warning_threshold_pct", 80)
    critical = settings.get("critical_threshold_pct", 100)

    if not 0 < warning < critical:
        raise ValueError("Invalid thresholds")

    # A set gives efficient membership checks for historical and newly generated IDs.
    seen = set(previous_alerts)
    events = []

    for row in budget_status:
        spent = row["spent_cents"]
        limit = row["limit_cents"]

        # A single large transaction can reach both thresholds in the same check.
        reached = reached_thresholds(spent, limit, warning, critical)
        for threshold, level in (
            (warning, "warning"),
            (critical, "critical"),
        ):
            if threshold not in reached:
                continue

            # Stable identity: the same profile, month, category and threshold identify one alert.
            event_id = (
                f"{row['profile_id']}:{row['month']}:"
                f"{row['category']}:{threshold}"
            )

            # Skip an already recorded alert; generating a candidate is not the same as delivering it.
            if event_id in seen:
                continue

            # Pass facts to the proactive layer, not a model-generated financial message.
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

            # Avoid duplicate events even if the input accidentally repeats a budget row.
            seen.add(event_id)

    return events
