"""Load a scenario and prepare its profile, history and scheduled events."""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path

import yaml

from penny.bank.ingestion import read_transactions
from penny.core.config import resolve
from penny.storage.contracts import validate_transaction


@dataclass
class Scenario:
    start: date
    duration_days: int
    scenario_path: Path
    profile_path: Path
    history_path: Path
    profile_data: dict
    account: dict
    history: list[dict]
    events_by_day: dict[int, list[dict]]
    last_day: int | None = None   # stop early (short runs); events are still validated for the full period


def _months_before(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 - months
    year, month = divmod(month_index, 12)
    month += 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def _group_events(events: list, start: date, duration_days: int) -> dict[int, list[dict]]:
    if not isinstance(events, list):
        raise ValueError("Scenario events must be a list")

    days: dict[int, list[dict]] = {}

    for event in events:
        if not isinstance(event, dict):
            raise ValueError("Each event must be a mapping")

        if "day" in event:
            day = event["day"]
            if type(day) is not int:
                raise ValueError("Event day must be an integer")
        elif "date" in event:
            # Older JSON scenarios with dates are still supported.
            day = (date.fromisoformat(str(event["date"])) - start).days + 1
        else:
            raise ValueError("Each event must have day")

        if not 1 <= day <= duration_days:
            raise ValueError("Event outside the simulation period")

        if event.get("type") not in ("message", "file", "upload_document", "bank_transaction", "proactive_candidate",
                                     "bank_outage", "model_outage"):
            raise ValueError(f"Unsupported event type: {event.get('type')}")

        days.setdefault(day, []).append(event)

    return days


def load_scenario(spec: dict) -> Scenario:
    start = date.fromisoformat(spec["start_date"])
    scenario_path = resolve(spec["scenario"])

    with scenario_path.open(encoding="utf-8") as handle:
        scenario = yaml.safe_load(handle)

    if not isinstance(scenario, dict):
        raise ValueError("Scenario must be a mapping")
    if scenario.get("profile", spec["profile"]) != spec["profile"]:
        raise ValueError("The scenario profile does not match the configuration")

    profile_path = resolve(scenario["profile_file"])
    history_path = resolve(scenario["history_file"])
    profile_data = json.loads(profile_path.read_text(encoding="utf-8"))
    profile = profile_data["profile"]
    account = dict(profile_data["account"])

    if profile["profile_id"] != spec["profile"] or account["profile_id"] != spec["profile"]:
        raise ValueError("The scenario profile does not match the configuration")

    history, _ = read_transactions(history_path)
    history = [validate_transaction(row) for row in history]

    if any(row["account_id"] != account["account_id"] for row in history):
        raise ValueError("History contains an account from a different profile")

    cutoff = _months_before(start, spec["history_months"])
    # The opening balance precedes the full supplied history.
    account["opening_balance_cents"] += sum(
        row["amount_cents"] for row in history if date.fromisoformat(row["posted_at"]) < cutoff
    )
    history = [row for row in history if cutoff <= date.fromisoformat(row["posted_at"]) < start]
    events_by_day = _group_events(scenario.get("events", []), start, spec["duration_days"])

    return Scenario(
        start=start,
        duration_days=spec["duration_days"],
        scenario_path=scenario_path,
        profile_path=profile_path,
        history_path=history_path,
        profile_data=profile_data,
        account=account,
        history=history,
        events_by_day=events_by_day,
        last_day=spec.get("last_day"),
    )
