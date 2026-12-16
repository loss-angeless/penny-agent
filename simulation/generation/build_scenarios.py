"""Build the 90-day A and B simulation scenarios from the dataset, the plan and the ground truth.

Run from the project root, after `generate_profiles`, `generate_documents` and `reference_outputs`:

    python -m simulation.generation.build_scenarios

It writes `simulation/scenarios/profile_<X>.yml` and `config/simulation_profile_<X>.yml`
(both generated: do not edit them by hand). Nothing is copied by hand:

- bank transactions: `datasets/profiles/timeline_<X>.csv`, each added to the mock bank on its own day;
- cash uploads: `datasets/cash/cash_uploads.json`, with the import result expected by the ground truth;
- bills: `datasets/documents/documents_manifest.json` (upload day, expected extraction route, labels file);
- questions, reminders and preferences: `llm_questions.json` (each question has its day);
- commands, bank and model outages, repeated manual candidates: `scenario_plan.json`;
- expected balances: `datasets/references/expected_results.json`.

Within a day, events run in this order: outages, bank transactions, cash files, bills,
`/balance` checks, commands, questions, manual candidates. The proactive wakes run after
the day's events. The documents must exist before a run: `python -m simulation.generation.generate_documents`.
"""
from __future__ import annotations

from datetime import date
import json
from pathlib import Path

import yaml

from simulation.evaluation.reference_outputs import DATASET_DIR, PLAN_FILE, QUESTIONS_FILE, load_transactions_csv

ROOT = Path(__file__).resolve().parents[2]
DOCUMENTS_MANIFEST = DATASET_DIR / "documents" / "documents_manifest.json"
ORDER = ["bank_outage", "model_outage", "bank_transaction", "file", "upload_document", "balance", "command",
         "savings", "message", "proactive_candidate"]


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def day_of(posted_at: str, start: str) -> int:
    return (date.fromisoformat(posted_at) - date.fromisoformat(start)).days + 1


def scenario_for(profile_id: str, expected: dict, questions: list[dict], manifest: dict | None = None,
                 plan: dict | None = None) -> dict:
    """Collect every event of one profile, attach the expected values and sort them by day."""
    manifest = read_json(DOCUMENTS_MANIFEST) if manifest is None else manifest
    plan = read_json(PLAN_FILE) if plan is None else plan
    truth = expected["profiles"][profile_id]["timeline"]
    own_plan = plan["profiles"][profile_id]
    balances = truth["daily_balance_cents"]
    events: list[tuple[int, str, dict]] = []   # (day, order key, event)

    def add(day: int, key: str, event: dict) -> None:
        # The key decides the order inside a day (see ORDER), e.g. outages before transactions.
        if not 1 <= day <= plan["duration_days"]:
            raise ValueError(f"Profile {profile_id}: event outside days 1-{plan['duration_days']}: {event}")
        events.append((day, key, {"day": day, **event}))

    for day in own_plan["bank_outage_days"]:
        add(day, "bank_outage", {"type": "bank_outage"})
    for day in own_plan["model_outage_days"]:
        add(day, "model_outage", {"type": "model_outage"})
    for row in load_transactions_csv(DATASET_DIR / "profiles" / f"timeline_{profile_id}.csv"):
        add(day_of(row["posted_at"], plan["start_date"]), "bank_transaction",
            {"type": "bank_transaction", "transaction": row})
    for outcome in truth["cash_uploads"]:
        add(outcome["day"], "file", {
            "type": "file", "file": outcome["file"],
            "expected_import": {k: outcome[k] for k in ("status", "imported", "skipped_duplicates", "error_rows")},
            "expected_balance_cents": balances[str(outcome["day"])]})
    for doc in manifest["documents"]:
        if doc["profile_id"] != profile_id:
            continue
        event = {"type": "upload_document", "file": doc["file"], "expected": doc["labels_file"],
                 "review": doc["review"], "expected_route": doc["route"]}
        if doc["case"] == "corrupt":
            event["expect_error"] = True
        add(doc["upload_day"], "upload_document", event)
    for command in own_plan["commands"]:
        for text in command["texts"]:
            add(command["day"], "command", {"type": "message", "text": text})
    for commitment in own_plan.get('commitments', []):
        add(commitment['day'], 'message', {'type': 'message', 'text': commitment['text'],
                                           'simulated_commitment': commitment['spec']})
        add(commitment['day'], 'message', {'type': 'message', 'text': 'confirm', 'flow': 'commitment_confirmation'})
    for action in truth.get('savings_actions', []):
        amount = action['amount_cents']
        # Clear either the ordinary menu or an optional model-generated proposal before
        # entering this scripted user request. No proposal is assumed to be delivered.
        texts = ['/savings', 'cancel', '/savings', action['direction'],
                 f'{amount // 100}.{amount % 100:02d}',
                 'cancel' if action['outcome'] == 'cancelled' else 'confirm']
        for index, text in enumerate(texts):
            event = {'type': 'message', 'text': text, 'flow': 'savings'}
            if index == len(texts) - 1:
                event['expected_savings'] = {key: action[key] for key in
                    ('balance_cents', 'transfer_count', 'account_balance_cents', 'response_contains')}
            add(action['day'], 'savings', event)
        if action['outcome'] == 'insufficient':
            add(action['day'], 'savings', {'type': 'message', 'text': 'cancel', 'flow': 'savings'})
    for question in questions:
        if question["profile"] == profile_id:
            event = {"type": "message", "text": question["question"]}
            if "simulated_tool" in question:
                event["simulated_tool"] = question["simulated_tool"]
            add(question["day"], "message", event)
            if (question.get('simulated_tool') or {}).get('tool') == 'create_financial_reminder':
                add(question['day'], 'message', {'type': 'message', 'text': 'confirm', 'flow': 'commitment_confirmation'})
    for day in own_plan["balance_check_days"]:
        add(day, "balance", {"type": "message", "text": "/balance", "expected_balance_cents": balances[str(day)]})
    for item in own_plan["manual_candidates"]:
        for day in item["days"]:
            add(day, "proactive_candidate", {"type": "proactive_candidate", "candidate": item["candidate"]})

    # Stable sort: same-day events of the same kind keep the order above (file order, question order).
    events.sort(key=lambda item: (item[0], ORDER.index(item[1])))
    return {
        "profile": profile_id,
        "profile_file": f"simulation/datasets/profiles/profile_{profile_id}_config.json",
        "history_file": f"simulation/datasets/profiles/profile_{profile_id}.json",
        "events": [event for _, _, event in events],
    }


def config_for(profile_id: str, plan: dict | None = None) -> dict:
    plan = read_json(PLAN_FILE) if plan is None else plan
    normal = yaml.safe_load((ROOT / "config/normal.yml").read_text(encoding="utf-8"))
    base = {"mode": "simulation", "model": normal["model"], "simulation": {},
            "paths": {"output": normal["paths"]["output"]}}
    base["simulation"].update({
        "profile": profile_id,
        "scenario": f"simulation/scenarios/profile_{profile_id}.yml",
        "start_date": plan["start_date"],
        "duration_days": plan["duration_days"],
        "history_months": 12,
    })
    return base


def main() -> None:
    expected = read_json(DATASET_DIR / "references" / "expected_results.json")
    questions = read_json(QUESTIONS_FILE)
    header = "# Generated by simulation/generation/build_scenarios.py: do not edit by hand.\n"
    for profile_id in sorted(expected["profiles"]):
        scenario = scenario_for(profile_id, expected, questions)
        targets = {
            ROOT / f"simulation/scenarios/profile_{profile_id}.yml": scenario,
            ROOT / f"config/simulation_profile_{profile_id}.yml": config_for(profile_id),
        }
        for path, content in targets.items():
            path.write_text(header + yaml.safe_dump(content, allow_unicode=True, sort_keys=False),
                            encoding="utf-8", newline="\n")
            print(f"Written {path.relative_to(ROOT)}")
        counts: dict[str, int] = {}
        for event in scenario["events"]:
            counts[event["type"]] = counts.get(event["type"], 0) + 1
        print(f"  profile {profile_id}: {len(scenario['events'])} events " + str(dict(sorted(counts.items()))))


if __name__ == "__main__":
    main()
