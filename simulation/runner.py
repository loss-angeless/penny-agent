"""Run local scenarios in isolation. No Telegram access."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import sys

from penny.core.config import load_config, resolve
from penny.core.db import PennyDB
from penny.core.services import PennyService
from penny.bank.client import connect_bank
from revoloot.store import MockBankStore
from penny.bank.sync import sync_transactions
from penny.agent.bank_tools import bank_tools
from penny.agent.graph import Conversation, build_graph
from penny.core.checkin import evaluate_candidates
from penny.core.preferences import Preferences, SimulationCategory, FEATURES
from penny.core.proactive import (
    ProactiveDecision,
    normalize_candidate,
    CheckContext,
    get_providers,
    candidate_feature,
)
from simulation.output import RunOutput, _run_identity
from simulation.scenario import load_scenario
from penny.agent.finance_tools import finance_tools
from penny.agent.document_tools import document_tools
from penny.documents.pipeline import DocumentPipeline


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


async def _handle_event(event, day, current_date, service, db, bank, session, account_id, output, agent, checkin):
    kind = event["type"]
    result = {"day": day, "date": current_date.isoformat(), "type": kind}

    try:
        if kind == "message":
            result["input"] = event["text"]
            if checkin.handles(event["text"]):
                result["response"] = {"type": "checkin_setup", "text": checkin.handle(event["text"], current_date)}
            elif agent is None or event["text"].startswith("/"):
                result["response"] = service.handle_message(event["text"])
            else:
                result["response"] = await agent.ask(event["text"], current_date)
        elif kind in ("file", "upload_document"):
            _handle_document(event, service, output, result)
        elif kind == "bank_transaction":
            result["response"] = bank.add_transactions(account_id, [event["transaction"]])
            result["sync"] = await sync_transactions(session, db, account_id, current_date)
        elif kind == "checkin_candidate":
            result["candidate"] = event.get("candidate")
            result["response"] = {"type": "candidate_queued"}

        if "expected_balance_cents" in event:
            result["expected_balance_cents"] = event["expected_balance_cents"]
            actual_balance = db.get_balance(account_id)["balance_cents"]
            result["passed"] = actual_balance == event["expected_balance_cents"]

    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"

    return result

async def _run_days(scenario, service, db, bank, session,
                    output, results, agent, clock, checkin, decider):

    account_id = scenario.account["account_id"]

    manual_features = set()
    for events in scenario.events_by_day.values():
        for event in events:
            if event['type'] == 'checkin_candidate' and isinstance(event.get('candidate'), dict):
                try:
                    manual_features.add(candidate_feature(event['candidate']))
                except ValueError:
                    pass
    providers = get_providers()

    for day in range(1, scenario.duration_days + 1):
        current_date = scenario.start + timedelta(days=day - 1)
        clock["date"] = current_date

        bank.set_date(current_date)
        sync = await sync_transactions(
            session, db, account_id, current_date
        )

        results.append({
            "day": day,
            "date": current_date.isoformat(),
            "type": "bank_sync",
            "response": sync,
        })

        try:
            tick = service.handle_day(current_date)
            results.append({
                "day": day,
                "date": current_date.isoformat(),
                "type": "day_tick",
                "response": tick,
            })
        except Exception as exc:
            results.append({
                "day": day,
                "date": current_date.isoformat(),
                "type": "day_tick",
                "error": str(exc),
            })
            print(f"Day {day} scheduler error: {exc}",
                  file=sys.stderr, flush=True)

        sync_failed = bool(sync.get("errors"))

        for event in scenario.events_by_day.get(day, []):
            result = await _handle_event(
                event, day, current_date, service, db,
                bank, session, account_id, output, agent, checkin
            )

            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)

            if event["type"] == "bank_transaction":
                sync_failed = (
                    sync_failed
                    or bool(result.get("error"))
                    or bool(result.get("sync", {}).get("errors"))
                    or bool(result.get("response", {}).get("errors"))
                )

        items = []

        for event in scenario.events_by_day.get(day, []):
            if event["type"] == "checkin_candidate":
                try:
                    candidate = normalize_candidate(
                        event.get("candidate"),
                        allow_legacy=True,
                    )
                    candidate['feature'] = candidate_feature(candidate)
                except ValueError as exc:
                    results.append({'day': day, 'date': current_date.isoformat(),
                                    'type': 'candidate_error', 'reason': str(exc)})
                    continue
                items.append(candidate)

        if providers and any(checkin.state(feature)["enabled"] for feature in FEATURES):
            context = CheckContext(
                account_id=account_id,
                current_date=current_date,
                database=output.path / "state.db",
                stale=sync_failed,
                last_bank_sync=(
                    None if sync_failed
                    else current_date.isoformat()
                ),
                history_incomplete=sync_failed,
            )

            errors = []
            collected = []

            for provider in providers:
                try:
                    candidates = await provider.collect(context)

                    for candidate in candidates:
                        item = normalize_candidate(candidate)
                        item['feature'] = candidate_feature(item)
                        if item['feature'] not in manual_features:
                            items.append(item)
                            collected.append(item)

                except Exception as exc:
                    errors.append(str(exc))

            results.append({
                "day": day,
                "date": current_date.isoformat(),
                "type": "provider_collection",
                "candidates": collected,
                "errors": errors,
            })

        for feature in FEATURES:
            if not checkin.state(feature)['enabled']:
                continue
            selected = [item for item in items if isinstance(item, dict) and candidate_feature(item) == feature]
            response = (await evaluate_candidates(SimulationCategory(checkin, feature), decider, current_date, selected)
                        if selected else {'status': 'no_candidate'})
            results.append({'day': day, 'date': current_date.isoformat(), 'type': 'checkin', 'feature': feature, 'response': response})

def _execute_run(config, scenario, output, service_factory, agent_factory, decider_factory):
    output.prepare(config)

    for path, label in (
        (scenario.scenario_path, "scenario"),
        (scenario.profile_path, "profile"),
        (scenario.history_path, "history"),
    ):
        output.record_input(path, label)

    db = PennyDB(output.path / "state.db")
    bank = MockBankStore(output.path / "bank.db")
    results = []

    try:
        db.initialize()
        db.create_profile(scenario.profile_data, scenario.account)

        account_id = scenario.account["account_id"]
        bank.initialize(scenario.account, scenario.start)
        bank.add_transactions(account_id, scenario.history)
        imported = db.import_transactions(account_id, scenario.history, "mock_bank")
        if imported["errors"]:
            raise ValueError(f"History import error: {imported['errors']}")

        service = service_factory(db, account_id)
        checkin = Preferences(db, account_id)
        with db.connection:
            for feature, preferences in scenario.profile_data.get('proactive', {}).items():
                if feature not in FEATURES: raise ValueError(f'Unknown proactive category: {feature}')
                checkin.set_state(feature, **preferences)
            if checkin.state('budget')['enabled']:
                month = scenario.start.strftime('%Y-%m')
                budgets = db.connection.execute('SELECT category,limit_cents FROM budgets WHERE profile_id=? AND month=?', (checkin.profile_id, month)).fetchall()
                if budgets:
                    checkin.save_budget(month, {row['category']: row['limit_cents'] for row in budgets})
        decider = decider_factory(config["model"])

        async def run_with_bank():
            async with connect_bank(output.path / "bank.db") as session:
                clock = {"date": scenario.start}
                tools = [
                    *bank_tools(db, session, account_id, clock),
                    *finance_tools(db, session, account_id, clock),
                    *document_tools(db, account_id, clock),
                ]

                agent = agent_factory(config["model"], tools)
                await _run_days(scenario, service, db, bank, session, output, results, agent, clock, checkin, decider)

        asyncio.run(run_with_bank())
        return output.path

    finally:
        bank.close()
        db.close()
        output.save_results(results)


def document_service(db, account_id):
    profile_id = db.get_account_info(account_id)['profile_id']
    return PennyService(db, account_id, DocumentPipeline(db, profile_id))


def run(config_path, service_factory=document_service, agent_factory=lambda config, tools: Conversation(build_graph(config, tools)), decider_factory=ProactiveDecision):
    config = load_config(config_path)
    if config["mode"] != "simulation":
        raise ValueError("Simulation requires mode: simulation")

    scenario = load_scenario(config["simulation"])
    output = RunOutput(resolve(config["paths"]["output"]))

    with output.capture_terminal():
        print(f"Simulation output: {output.path}", flush=True)
        return _execute_run(config, scenario, output, service_factory, agent_factory, decider_factory)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/simulation.yml")
    args = parser.parse_args()

    run(args.config)
