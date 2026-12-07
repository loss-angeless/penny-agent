"""Build the A and B simulation scenarios from the dataset and the expected results.

Run from the project root, after `generate_profiles`, `reference_outputs` and `generate_documents`:

    python -m simulation.build_scenarios

It writes `simulation/scenarios/profile_<X>.yml` and `config/simulation_profile_<X>.yml`.
Expected balances come from `expected_results.json` and documents from
`documents_manifest.json`, so nothing is copied by hand.
Each scenario starts on 2026-12-01 (a Tuesday) with the 12-month history loaded, then:

- day 1: `/balance`, check-in enabled with a weekly limit of 1, and the standard
  questions except the document ones;
- day 3: the profile's documents are uploaded (labels only go to the evaluator);
- day 4: the document questions, after the upload;
- the demo transactions on their own day, each with the balance expected after it;
- synthetic check-in candidates built from the ground truth, in the format Finance will
  use (`source`, `event_id`, `facts`): on the warning day two candidates (budget warning
  and savings reminder), the next day a new candidate in the same calendar week (weekly
  limit), on the critical day the critical alert in a new week, the day after the
  warning again (repeated event_id);
- quiet days, and a final `/balance` on day 10.

The documents themselves must exist before a run: `python -m simulation.generate_documents`.
"""
from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path

import yaml

from simulation.reference_outputs import DATASET_DIR, QUESTIONS_FILE, load_transactions_csv

ROOT = Path(__file__).resolve().parents[1]
START_DATE = date(2026, 12, 1)
DURATION_DAYS = 14
FINAL_CHECK_DAY = 10
DOCUMENT_UPLOAD_DAY = 3
DOCUMENT_QUESTION_DAY = 4
CHECKIN_SETUP = ["/checkin", "enable", "1"]  # enable with a weekly limit of 1
DOCUMENTS_MANIFEST = DATASET_DIR / "documents_manifest.json"


def day_number(iso_date: str) -> int:
    return (date.fromisoformat(iso_date) - START_DATE).days + 1


def week_start(day: int) -> date:
    current = START_DATE + timedelta(days=day - 1)
    return current - timedelta(days=current.weekday())


def money(cents: int) -> str:
    return f"{cents / 100:.2f} EUR"


def budget_candidate(step: dict) -> dict:
    """A budget threshold event as Finance would report it, with values from the ground truth."""
    budget = step["budget"]
    event_key = step["new_alerts"][0]  # "<profile>:<YYYY-MM>:<category>:<threshold>"
    _, month, category, threshold = event_key.split(":")
    return {"source": "finance", "event_id": event_key, "facts": {
        "kind": "budget_threshold", "month": month, "category": category, "threshold_pct": int(threshold),
        "level": budget["level"], "spent_cents": budget["spent_cents"], "limit_cents": budget["limit_cents"],
        "remaining_cents": budget["remaining_cents"], "spent": money(budget["spent_cents"]),
        "limit": money(budget["limit_cents"]), "remaining": money(budget["remaining_cents"])}}


def savings_candidate(profile_id: str, results: dict) -> dict:
    goal_id, goal = sorted(results["savings"].items())[0]
    return {"source": "finance", "event_id": f"{profile_id}:2026-12:savings:{goal_id}", "facts": {
        "kind": "savings_progress", "goal": goal["name"], "progress_cents": goal["progress_cents"],
        "target_cents": goal["target_cents"], "progress_pct": goal["progress_pct"], "deadline": goal["deadline"],
        "as_of_date": goal["as_of_date"], "progress": money(goal["progress_cents"]),
        "target": money(goal["target_cents"])}}


def checkin_events(profile_id: str, results: dict) -> list[dict]:
    steps = {step["budget"]["level"]: step for step in results["demo"]["steps"]}
    warning, critical = budget_candidate(steps["warning"]), budget_candidate(steps["critical"])
    savings = savings_candidate(profile_id, results)
    warning_day, critical_day = day_number(steps["warning"]["posted_at"]), day_number(steps["critical"]["posted_at"])
    if week_start(warning_day) != week_start(warning_day + 1) or week_start(warning_day) == week_start(critical_day):
        raise ValueError("The warning and the next day must share a week; the critical day must be in the next one")
    return [
        {"day": warning_day, "type": "checkin_candidate", "candidate": warning},
        {"day": warning_day, "type": "checkin_candidate", "candidate": savings},
        {"day": warning_day + 1, "type": "checkin_candidate", "candidate": savings},
        {"day": critical_day, "type": "checkin_candidate", "candidate": critical},
        {"day": critical_day + 1, "type": "checkin_candidate", "candidate": warning},
    ]


def document_events(profile_id: str, manifest: dict) -> list[dict]:
    events = []
    for doc in manifest["documents"]:
        if doc["profile_id"] == profile_id:
            event = {"day": DOCUMENT_UPLOAD_DAY, "type": "upload_document",
                     "file": doc["file"], "expected": doc["labels_file"]}
            if doc["review"]:
                event["review"] = True
            events.append(event)
    return events


def scenario_for(profile_id: str, expected: dict, questions: list[dict], manifest: dict | None = None) -> dict:
    if manifest is None:
        manifest = json.loads(DOCUMENTS_MANIFEST.read_text(encoding="utf-8"))
    results = expected["profiles"][profile_id]
    own = [q for q in questions if q["profile"] == profile_id]
    events: list[dict] = [{"day": 1, "type": "message", "text": "/balance",
                           "expected_balance_cents": results["closing_balance_cents"]}]
    events += [{"day": 1, "type": "message", "text": text} for text in CHECKIN_SETUP]
    events += [{"day": 1, "type": "message", "text": q["question"]} for q in own if q["intent"] != "documents"]
    events += document_events(profile_id, manifest)
    events += [{"day": DOCUMENT_QUESTION_DAY, "type": "message", "text": q["question"]}
               for q in own if q["intent"] == "documents"]
    demo = load_transactions_csv(DATASET_DIR / f"demo_events_{profile_id}.csv")
    for row, step in zip(demo, results["demo"]["steps"], strict=True):
        events.append({"day": day_number(row["posted_at"]), "type": "bank_transaction", "transaction": row,
                       "expected_balance_cents": step["balance_after_cents"]})
    events += checkin_events(profile_id, results)
    events.append({"day": FINAL_CHECK_DAY, "type": "message", "text": "/balance",
                   "expected_balance_cents": results["demo"]["final_balance_cents"]})
    events.sort(key=lambda event: event["day"])  # stable sort: same-day events keep the order above
    return {
        "profile": profile_id,
        "profile_file": f"simulation/datasets/profile_{profile_id}_config.json",
        "history_file": f"simulation/datasets/profile_{profile_id}.json",
        "events": events,
    }


def config_for(profile_id: str) -> dict:
    base = yaml.safe_load((ROOT / "config/simulation.yml").read_text(encoding="utf-8"))
    base["simulation"].update({
        "profile": profile_id,
        "scenario": f"simulation/scenarios/profile_{profile_id}.yml",
        "start_date": START_DATE.isoformat(),
        "duration_days": DURATION_DAYS,
        "history_months": 12,
    })
    return base


def main() -> None:
    expected = json.loads((DATASET_DIR / "expected_results.json").read_text(encoding="utf-8"))
    questions = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))
    header = "# Generated by simulation/build_scenarios.py: do not edit by hand.\n"
    for profile_id in sorted(expected["profiles"]):
        targets = {
            ROOT / f"simulation/scenarios/profile_{profile_id}.yml": scenario_for(profile_id, expected, questions),
            ROOT / f"config/simulation_profile_{profile_id}.yml": config_for(profile_id),
        }
        for path, content in targets.items():
            path.write_text(header + yaml.safe_dump(content, allow_unicode=True, sort_keys=False),
                            encoding="utf-8", newline="\n")
            print(f"Written {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
