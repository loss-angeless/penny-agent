"""Run local scenarios in isolation. No Telegram access."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
import traceback
from contextlib import redirect_stdout, redirect_stderr
from zoneinfo import ZoneInfo
import uuid
import yaml

from penny.bank.ingestion import read_transactions
from penny.core.config import load_config, resolve
from penny.core.db import PennyDB
from penny.core.services import PennyService


def _months_before(day, months):
    n = day.year * 12 + day.month - 1 - months
    year, month = divmod(n, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


class _Tee:
    """Write Python output to the terminal and the run log."""
    def __init__(self, terminal, logfile):
        self.terminal = terminal
        self.logfile = logfile

    def write(self, text):
        self.terminal.write(text)
        self.logfile.write(text)
        self.flush()
        return len(text)

    def flush(self):
        self.terminal.flush()
        self.logfile.flush()

    def isatty(self):
        return self.terminal.isatty()


def _run_identity(instant):
    """Get a Rome-time folder prefix and explicit local/UTC timestamps."""
    if instant.tzinfo is None:
        raise ValueError("An aware timestamp is required")
    utc = instant.astimezone(timezone.utc)
    local = utc.astimezone(ZoneInfo("Europe/Rome"))
    return local.strftime("%Y-%m-%d_%H-%M-%S"), {
        "started_at_rome": local.isoformat(),
        "started_at_utc": utc.isoformat().replace("+00:00", "Z"),
        "timezone": "Europe/Rome",
    }


def evaluate_document(service, response, labels, review, result):
    """Compare a real proposal with labels, then simulate a user review if requested."""
    if not isinstance(response, dict) or response.get("type") != "document_proposal":
        result["document_evaluation"] = {"status": "unavailable", "reason": "Document proposal was not produced"}
        return
    fields = response.get("fields")
    document_id = response.get("document_id")
    if not isinstance(fields, dict) or not isinstance(document_id, str) or not document_id:
        result["document_evaluation"] = {"status": "error", "reason": "Invalid document proposal"}
        return
    mismatches = {key: {"expected": expected, "extracted": fields.get(key)}
                  for key, expected in labels.items() if key not in fields or fields[key] != expected}
    evaluation = {"status": "evaluated", "extraction_passed": not mismatches,
                  "mismatches": mismatches, "confirmation_requested": response.get("needs_confirmation", False)}
    result["document_evaluation"] = evaluation
    if review:
        corrections = {key: value["expected"] for key, value in mismatches.items()}
        try:
            evaluation["review_response"] = service.confirm_document(document_id, corrections)
            evaluation["final_document"] = service.get_document(document_id)
            final = evaluation["final_document"]
            evaluation["final_matches_labels"] = isinstance(final, dict) and all(
                key in final and final[key] == expected for key, expected in labels.items())
            if not evaluation["final_matches_labels"]:
                evaluation["review_error"] = "Confirmed document is missing or does not match labels"
        except Exception as exc:
            evaluation["review_error"] = f"{type(exc).__name__}: {exc}"


def run(config_path, service_factory=PennyService):
    config = load_config(config_path)
    if config["mode"] != "simulation":
        raise ValueError("Simulation requires mode: simulation")
    spec = config["simulation"]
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
    profile, account = profile_data["profile"], dict(profile_data["account"])
    if profile["profile_id"] != spec["profile"] or account["profile_id"] != spec["profile"]:
        raise ValueError("The scenario profile does not match the configuration")
    history, _ = read_transactions(history_path)
    cutoff = _months_before(start, spec["history_months"])
    from penny.core.contracts import validate_transaction
    history = [validate_transaction(row) for row in history]
    if any(row["account_id"] != account["account_id"] for row in history):
        raise ValueError("History contains an account from a different profile")
    # The contract opening balance is from before the full supplied history.
    account["opening_balance_cents"] += sum(row["amount_cents"] for row in history if date.fromisoformat(row["posted_at"]) < cutoff)
    rows = [row for row in history if cutoff <= date.fromisoformat(row["posted_at"]) < start]
    events = scenario.get("events", [])
    if not isinstance(events, list):
        raise ValueError("Scenario events must be a list")
    days = {}
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("Each event must be a mapping")
        if "day" in event:
            day = event["day"]
            if type(day) is not int:
                raise ValueError("Event day must be an integer")
        elif "date" in event:  # Older JSON scenarios are valid YAML.
            day = (date.fromisoformat(str(event["date"])) - start).days + 1
        else:
            raise ValueError("Each event must have day")
        if not 1 <= day <= spec["duration_days"]:
            raise ValueError("Event outside the simulation period")
        if event.get("type") not in ("message", "file", "upload_document", "bank_transaction"):
            raise ValueError(f"Unsupported event type: {event.get('type')}")
        days.setdefault(day, []).append(event)
    output = resolve(config["paths"]["output"])
    output.mkdir(parents=True, exist_ok=True)
    prefix, metadata = _run_identity(datetime.now(timezone.utc))
    run_dir = output / (prefix + "_" + uuid.uuid4().hex[:8])
    run_dir.mkdir()
    with (run_dir / "run.log").open("w", encoding="utf-8", buffering=1) as log:
        with redirect_stdout(_Tee(sys.stdout, log)), redirect_stderr(_Tee(sys.stderr, log)):
            try:
                print(f"Simulation output: {run_dir}", flush=True)
                (run_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
                return _execute_run(run_dir, config, scenario_path, profile_path, history_path,
                                    profile, account, profile_data, rows, days, start, spec, service_factory)
            except BaseException:
                traceback.print_exc()
                raise


def _execute_run(run_dir, config, scenario_path, profile_path, history_path, profile, account,
                 profile_data, rows, days, start, spec, service_factory):
    (run_dir / "inputs").mkdir()
    (run_dir / "config.yml").write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    manifest = []
    def record_input(path, label):
        path = Path(path)
        target = run_dir / "inputs" / (f"{len(manifest):03d}_" + path.name)
        shutil.copyfile(path, target)
        manifest.append({"role": label, "source": str(path), "copy": str(target.relative_to(run_dir)), "sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
    for source, label in ((scenario_path,"scenario"),(profile_path,"profile"),(history_path,"history")):
        record_input(source, label)
    db = PennyDB(run_dir / "state.db")
    results = []
    try:
        db.initialize()
        with db.connection:
            db.connection.execute("INSERT INTO profiles VALUES (:profile_id,:name,:employment_type,:expected_monthly_income_cents)", profile)
            db.connection.execute("INSERT INTO accounts VALUES (:account_id,:profile_id,:opening_balance_cents,:currency)", account)
            for table, columns in (("settings", ("profile_id","telegram_chat_id","report_frequency_days","warning_threshold_pct","critical_threshold_pct","notifications_enabled")), ("budgets", ("budget_id","profile_id","month","category","limit_cents")), ("savings_goals", ("goal_id","profile_id","name","target_cents","deadline")), ("savings_contributions", ("contribution_id","goal_id","date","amount_cents"))):
                values = profile_data.get(table, [])
                if isinstance(values, dict): values = [values]
                for item in values:
                    db.connection.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join(':'+c for c in columns)})", item)
        imported = db.import_transactions(account["account_id"], rows, "mock_bank")
        if imported["errors"]:
            raise ValueError(f"History import error: {imported['errors']}")
        service = service_factory(db, account["account_id"])
        for day in range(1, spec["duration_days"] + 1):
            current_date = start + timedelta(days=day - 1)
            # Run the daily scheduler before user events, even on quiet days.
            try:
                tick = service.handle_day(current_date)
                results.append({"day": day, "date": current_date.isoformat(), "type": "day_tick", "response": tick})
            except Exception as exc:
                results.append({"day": day, "date": current_date.isoformat(), "type": "day_tick", "error": str(exc)})
                print(f"Day {day} scheduler error: {exc}", file=sys.stderr, flush=True)
            for event in days.get(day, []):
                kind = event["type"]
                result = {"day": day, "date": current_date.isoformat(), "type": kind}
                try:
                    if kind == "message":
                        result["input"] = event["text"]
                        result["response"] = service.handle_message(event["text"])
                    elif kind in ("file", "upload_document"):
                        source = resolve(event.get("file", event.get("path")))
                        record_input(source, "event_file")
                        copied = run_dir / manifest[-1]["copy"]
                        labels = None
                        if kind == "upload_document":
                            label_path = resolve(event["expected"])
                            record_input(label_path, "document_labels")
                            labels = json.loads(label_path.read_text(encoding="utf-8"))
                            if not isinstance(labels, dict) or not labels:
                                raise ValueError("Document labels must be a non-empty object")
                        # Labels are only used by the evaluator, never passed to extraction.
                        response = service.handle_file(copied)
                        result["response"] = response
                        if labels is not None:
                            evaluate_document(service, response, labels, bool(event.get("review", False)), result)
                    elif kind == "bank_transaction":
                        result["response"] = db.import_transactions(account["account_id"], [event["transaction"]], "mock_bank")
                    if "expected_balance_cents" in event:
                        result["expected_balance_cents"] = event["expected_balance_cents"]
                        result["passed"] = db.get_balance(account["account_id"])["balance_cents"] == event["expected_balance_cents"]
                except Exception as exc:
                    result["error"] = f"{type(exc).__name__}: {exc}"
                results.append(result)
                print(json.dumps(result, ensure_ascii=False), flush=True)
        return run_dir
    finally:
        db.close()
        (run_dir / "inputs.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (run_dir / "events.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/simulation.yml")
    args = parser.parse_args()
    run(args.config)
