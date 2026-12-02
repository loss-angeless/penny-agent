"""Run local scenarios in isolation. No Telegram access."""
from __future__ import annotations

from datetime import timedelta
import json
import sys

from penny.core.config import load_config, resolve
from penny.core.db import PennyDB
from penny.core.services import PennyService
from penny.simulation.output import RunOutput, _run_identity
from penny.simulation.scenario import load_scenario


def evaluate_document(service, response, labels, review, result):
    """Compare a real proposal with labels, then simulate a user review if requested."""
    if not isinstance(response, dict) or response.get("type") != "document_proposal":
        result["document_evaluation"] = {
            "status": "unavailable",
            "reason": "Document proposal was not produced",
        }
        return

    fields = response.get("fields")
    document_id = response.get("document_id")

    if not isinstance(fields, dict) or not isinstance(document_id, str) or not document_id:
        result["document_evaluation"] = {"status": "error", "reason": "Invalid document proposal"}
        return

    mismatches = {
        key: {"expected": expected, "extracted": fields.get(key)}
        for key, expected in labels.items()
        if key not in fields or fields[key] != expected
    }
    evaluation = {
        "status": "evaluated",
        "extraction_passed": not mismatches,
        "mismatches": mismatches,
        "confirmation_requested": response.get("needs_confirmation", False),
    }
    result["document_evaluation"] = evaluation

    if review:
        corrections = {key: value["expected"] for key, value in mismatches.items()}

        try:
            evaluation["review_response"] = service.confirm_document(document_id, corrections)
            evaluation["final_document"] = service.get_document(document_id)
            final = evaluation["final_document"]
            evaluation["final_matches_labels"] = isinstance(final, dict) and all(
                key in final and final[key] == expected for key, expected in labels.items()
            )

            if not evaluation["final_matches_labels"]:
                evaluation["review_error"] = "Confirmed document is missing or does not match labels"

        except Exception as exc:
            evaluation["review_error"] = f"{type(exc).__name__}: {exc}"


def _handle_document(event, service, output, result):
    """Pass an uploaded file to the service, then compare its response with labels."""
    source = resolve(event.get("file", event.get("path")))
    copied = output.record_input(source, "event_file")
    labels = None

    if event["type"] == "upload_document":
        label_path = resolve(event["expected"])
        output.record_input(label_path, "document_labels")
        labels = json.loads(label_path.read_text(encoding="utf-8"))

        if not isinstance(labels, dict) or not labels:
            raise ValueError("Document labels must be a non-empty object")

    # Labels are only used by the evaluator, never passed to extraction.
    response = service.handle_file(copied)
    result["response"] = response

    if labels is not None:
        evaluate_document(service, response, labels, bool(event.get("review", False)), result)


def _handle_event(event, day, current_date, service, db, account_id, output):
    kind = event["type"]
    result = {"day": day, "date": current_date.isoformat(), "type": kind}

    try:
        if kind == "message":
            result["input"] = event["text"]
            result["response"] = service.handle_message(event["text"])
        elif kind in ("file", "upload_document"):
            _handle_document(event, service, output, result)
        elif kind == "bank_transaction":
            result["response"] = db.import_transactions(account_id, [event["transaction"]], "mock_bank")

        if "expected_balance_cents" in event:
            result["expected_balance_cents"] = event["expected_balance_cents"]
            actual_balance = db.get_balance(account_id)["balance_cents"]
            result["passed"] = actual_balance == event["expected_balance_cents"]

    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"

    return result


def _run_days(scenario, service, db, output, results):
    account_id = scenario.account["account_id"]

    for day in range(1, scenario.duration_days + 1):
        current_date = scenario.start + timedelta(days=day - 1)

        # Run the daily scheduler before user events, even on quiet days.
        try:
            tick = service.handle_day(current_date)
            results.append({"day": day, "date": current_date.isoformat(), "type": "day_tick", "response": tick})
        except Exception as exc:
            results.append({"day": day, "date": current_date.isoformat(), "type": "day_tick", "error": str(exc)})
            print(f"Day {day} scheduler error: {exc}", file=sys.stderr, flush=True)

        for event in scenario.events_by_day.get(day, []):
            result = _handle_event(event, day, current_date, service, db, account_id, output)
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)


def _execute_run(config, scenario, output, service_factory):
    output.prepare(config)

    for path, label in (
        (scenario.scenario_path, "scenario"),
        (scenario.profile_path, "profile"),
        (scenario.history_path, "history"),
    ):
        output.record_input(path, label)

    db = PennyDB(output.path / "state.db")
    results = []

    try:
        db.initialize()
        db.create_profile(scenario.profile_data, scenario.account)

        account_id = scenario.account["account_id"]
        imported = db.import_transactions(account_id, scenario.history, "mock_bank")
        if imported["errors"]:
            raise ValueError(f"History import error: {imported['errors']}")

        service = service_factory(db, account_id)
        _run_days(scenario, service, db, output, results)
        return output.path

    finally:
        db.close()
        output.save_results(results)


def run(config_path, service_factory=PennyService):
    config = load_config(config_path)
    if config["mode"] != "simulation":
        raise ValueError("Simulation requires mode: simulation")

    scenario = load_scenario(config["simulation"])
    output = RunOutput(resolve(config["paths"]["output"]))

    with output.capture_terminal():
        print(f"Simulation output: {output.path}", flush=True)
        return _execute_run(config, scenario, output, service_factory)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/simulation.yml")
    args = parser.parse_args()

    run(args.config)
