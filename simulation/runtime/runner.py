"""Run local scenarios in isolation. No Telegram access."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import json
import sys

from penny.core.config import load_config, resolve
from penny.storage.db import PennyDB
from penny.core.services import PennyService
from penny.core.dialogs.savings import Savings
from penny.proactive.commitments.dialog import CommitmentDialog
from penny.bank.client import connect_bank
from revoloot.store import MockBankStore
from penny.bank.sync import sync_transactions
from penny.agent.tools.bank_tools import bank_tools
from penny.agent.graph import Conversation, build_graph
from penny.core.dialogs.preferences import Preferences, FEATURES
from penny.proactive.cycle.decision import ProactiveDecision
from simulation.runtime.output import RunOutput
from simulation.runtime.scenario import load_scenario
from penny.agent.tools.finance_tools import finance_tools
from penny.agent.tools.memory_tools import memory_tools
from penny.proactive.memory import Autonomy, wake_times
from penny.proactive.cycle.scheduler import CentralProactive
from penny.agent.tools.document_tools import document_tools
from penny.documents.ingestion.pipeline import DocumentPipeline
from simulation.runtime.decisions import ScriptedDecision, UnavailableDecision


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


def pdf_route(path):
    """The route the document pipeline takes for a PDF: `text` when every page has a text layer
    (direct extraction), `ocr` otherwise, `invalid` when the file cannot be read as a PDF.
    It repeats the first check of `penny.documents.ingestion.extract.extract_text` without running OCR."""
    import pypdf

    try:
        with open(path, "rb") as source:
            pages = [(page.extract_text() or "").strip() for page in pypdf.PdfReader(source).pages]
    except Exception:
        return "invalid"
    return "text" if pages and all(pages) else "ocr"


def evaluate_import(response, expected, result):
    """Compare a cash-file import with the ground truth (status, counts and rejected rows)."""
    status = {"import": "processed", "import_error": "rejected"}.get((response or {}).get("type"), "unexpected")
    actual = {"status": status, "imported": (response or {}).get("imported", 0),
              "skipped_duplicates": (response or {}).get("skipped_duplicates", 0),
              "error_rows": sorted(item.get("row") for item in (response or {}).get("errors", []))}
    result["import_evaluation"] = {"expected": expected, "actual": actual, "passed": actual == expected}


def _handle_document(event, service, output, result):
    """Pass an uploaded file to the service, then compare its response with labels."""
    source = resolve(event.get("file", event.get("path")))
    copied = output.record_input(source, "event_file")
    labels = None
    if event["type"] == "upload_document" and source.suffix.lower() == ".pdf":
        result["extraction_route"] = pdf_route(source)
        if "expected_route" in event:
            result["expected_route"] = event["expected_route"]
            result["route_matches"] = result["extraction_route"] == event["expected_route"]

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
    if "expected_import" in event:
        evaluate_import(response, event["expected_import"], result)


def _simulated_tool(event, db, account_id):
    """Without an agent, apply the tool call the scenario expects for this message, and say so.
    Used only by deterministic runs: the real model's own tool choice is tested with `--agent model`."""
    spec = event["simulated_tool"]
    store = Autonomy(db, account_id)
    if spec["tool"] == "create_financial_reminder":
        output = store.add_reminder(spec["args"]["description"], spec["args"]["due_at"])
    elif spec["tool"] == "set_response_preference":
        store.update(response_preference=spec["args"]["preference"])
        output = {"preference": spec["args"]["preference"]}
    else:
        raise ValueError(f"Unsupported simulated tool: {spec['tool']}")
    return {"type": "simulated_tool", "tool": spec["tool"], "args": spec["args"], "output": output}


async def _handle_event(event, day, current_date, service, db, bank, session, account_id, output, agent, preferences, dialog,
                        bank_down=False):
    kind = event["type"]
    result = {"day": day, "date": current_date.isoformat(), "type": kind}

    try:
        if kind == "message":
            result["input"] = event["text"]
            savings = Savings(db, account_id)
            if savings.handles(event['text']):
                try:
                    if bank_down and event['text'].strip().lower() != 'cancel':
                        raise ConnectionError('bank_unavailable')
                    response = await savings.handle(event['text'], session, current_date)
                except (OSError, RuntimeError, ValueError, ExceptionGroup):
                    response = 'Savings operation could not be completed. Check the balance and try again, or cancel.'
                result['response'] = {'type': 'savings', 'text': response}
            elif preferences.handles(event["text"]):
                result["response"] = {"type": "preferences_setup", "text": preferences.handle(event["text"], current_date)}
            elif dialog.handles(event['text']):
                if agent is None:
                    spec = event.get('simulated_commitment')
                    source = event.get('simulated_tool') or {}
                    if source.get('tool') == 'create_financial_reminder':
                        spec = {'kind': 'reminder', **source['args']}
                    dialog.model.spec = spec
                result['response'] = {'type': 'commitment_dialog', 'text': await dialog.handle(event['text'], current_date),
                                      'interpretation': 'scripted' if agent is None else 'model'}
            elif agent is None and "simulated_tool" in event:
                result["response"] = _simulated_tool(event, db, account_id)
            elif agent is None or event["text"].startswith("/"):
                result["response"] = service.handle_message(event["text"])
            else:
                result["response"] = await agent.ask(event["text"], current_date)
        elif kind in ("file", "upload_document"):
            _handle_document(event, service, output, result)
        elif kind == "bank_transaction":
            result["response"] = bank.add_transactions(account_id, [event["transaction"]])
            if bank_down:
                result["sync"] = {"imported": 0, "skipped_duplicates": 0, "errors": ["bank_unavailable"]}
            else:
                result["sync"] = await sync_transactions(session, db, account_id, current_date - timedelta(days=1))
        elif kind == "proactive_candidate":
            result["candidate"] = event.get("candidate")
            result["response"] = {"type": "candidate_queued"}
        elif kind == "bank_outage":
            result["response"] = {"type": "bank_unavailable", "text": "Penny cannot reach the bank today"}
        elif kind == "model_outage":
            result["response"] = {"type": "model_unavailable", "text": "Proactive decisions fail today"}

        if "expected_balance_cents" in event:
            result["expected_balance_cents"] = event["expected_balance_cents"]
            actual_balance = db.get_balance(account_id)["balance_cents"]
            result["actual_balance_cents"] = actual_balance
            result["passed"] = actual_balance == event["expected_balance_cents"]

        if 'expected_savings' in event:
            expected = event['expected_savings']
            result['expected_savings'] = expected
            pot = bank.get_savings(account_id)
            result['actual_savings'] = {'balance_cents': pot['balance_cents'],
                'transfer_count': len(pot['transfers']),
                'account_balance_cents': db.get_balance(account_id)['balance_cents']}
            result['savings_passed'] = (result['actual_savings'] == {key: expected[key] for key in result['actual_savings']}
                and expected['response_contains'] in (result.get('response') or {}).get('text', ''))

    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"

    if event.get("expect_error"):
        # A malformed file must fail visibly, without producing a document.
        result["expected_error"] = True
        result["passed"] = "error" in result or (result.get("response") or {}).get("type") != "document_proposal"

    return result

async def _run_days(scenario, service, db, bank, session,
                    output, results, agent, clock, preferences, decider, dialog):

    account_id = scenario.account["account_id"]
    # Scenarios built by hand in tests may not have last_day.
    last_day = min(scenario.duration_days, getattr(scenario, "last_day", None) or scenario.duration_days)

    for day in range(1, last_day + 1):
        current_date = scenario.start + timedelta(days=day - 1)
        clock["date"] = current_date
        kinds = {event["type"] for event in scenario.events_by_day.get(day, [])}
        bank_down = "bank_outage" in kinds

        bank.set_date(current_date)
        if bank_down:
            # The bank cannot be reached all day: no daily sync, data stays at the previous day.
            sync = {'imported': 0, 'skipped_duplicates': 0, 'errors': ['bank_unavailable']}
        else:
            try:
                sync = await sync_transactions(session, db, account_id, current_date - timedelta(days=1))
            except Exception as exc:
                sync = {'imported': 0, 'skipped_duplicates': 0, 'errors': [type(exc).__name__]}

        results.append({
            "day": day,
            "date": current_date.isoformat(),
            "type": "bank_sync",
            "response": sync,
        })

        # Optional hook for injected simulation services that need a daily clock.
        if hasattr(service, 'handle_day'):
            try:
                tick = service.handle_day(current_date)
                results.append({"day": day, "date": current_date.isoformat(), "type": "day_tick", "response": tick})
            except Exception as exc:
                results.append({"day": day, "date": current_date.isoformat(), "type": "day_tick", "error": str(exc)})
                print(f"Day {day} service hook error: {exc}", file=sys.stderr, flush=True)

        sync_failed = bool(sync.get("errors"))

        for event in scenario.events_by_day.get(day, []):
            result = await _handle_event(
                event, day, current_date, service, db,
                bank, session, account_id, output, agent, preferences, dialog, bank_down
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

        manual = [event.get("candidate") for event in scenario.events_by_day.get(day, [])
                  if event["type"] == "proactive_candidate" and isinstance(event.get("candidate"), dict)]
        engine = CentralProactive(db, account_id, output.path / "state.db",
                                  UnavailableDecision() if "model_outage" in kinds else decider)
        state = engine.store.state()
        for scheduled_time in wake_times(state["wakes_per_day"]):
            now = datetime.combine(current_date, scheduled_time, ZoneInfo("Europe/Rome"))
            wake = await engine.wake(now, sync_failed, None if sync_failed else (current_date - timedelta(days=1)).isoformat(), manual)
            sent = []
            async def simulated_send(message):
                sent.append(message)
            delivery = await engine.deliver(now, simulated_send)
            results.append({"day": day, "date": current_date.isoformat(), "time": now.isoformat(),
                            "type": "proactive_wake", "decider": type(engine.decider).__name__,
                            "response": wake, "delivery": delivery, "messages": sent})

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
        preferences = Preferences(db, account_id)
        autonomy = Autonomy(db, account_id)
        shared = scenario.profile_data.get("autonomy", {})
        if shared:
            autonomy.update(**{key: shared[key] for key in ("enabled", "wakes_per_day", "report_days", "response_preference") if key in shared})
        with db.connection:
            for feature, settings in scenario.profile_data.get('proactive', {}).items():
                if feature not in FEATURES: raise ValueError(f'Unknown proactive category: {feature}')
                preferences.set_state(feature, **settings)
            if preferences.state('budget')['enabled']:
                month = scenario.start.strftime('%Y-%m')
                budgets = db.connection.execute('SELECT category,limit_cents FROM budgets WHERE profile_id=? AND month=?', (preferences.profile_id, month)).fetchall()
                if budgets:
                    preferences.save_budget(month, {row['category']: row['limit_cents'] for row in budgets})
        decider = decider_factory(config["model"])

        async def run_with_bank():
            async with connect_bank(output.path / "bank.db") as session:
                clock = {"date": scenario.start}
                tools = [
                    *bank_tools(db, session, account_id, clock),
                    *finance_tools(db, session, account_id, clock),
                    *document_tools(db, account_id, clock, allow_payment_updates=True),
                    *memory_tools(db, account_id),
                ]

                if agent_factory is None:
                    agent = Conversation(build_graph(config["model"], tools,
                        response_preference=lambda: autonomy.state()['response_preference']))
                else:
                    agent = agent_factory(config["model"], tools)
                if agent is None:
                    class ScriptedInterpreter:
                        spec = None
                        async def ainvoke(self, messages):
                            from types import SimpleNamespace
                            if 'Classify this input' in messages[0].content:
                                return SimpleNamespace(content=json.dumps({'decision': 'allow' if self.spec else 'off_topic', 'reason': 'scripted', 'intent': 'action'}))
                            return SimpleNamespace(content=json.dumps({'kind': 'unknown', 'description': '', 'due_at': '', 'interval_days': 0, 'report_days': 0, 'category': '', 'threshold_pct': 0, **(self.spec or {})}))
                    model = ScriptedInterpreter()
                else:
                    from penny.agent.guardrails import local_model
                    model = local_model(config['model'])
                dialog = CommitmentDialog(db, account_id, model)
                await _run_days(scenario, service, db, bank, session, output, results, agent, clock, preferences, decider, dialog)

        asyncio.run(run_with_bank())
        return output.path

    finally:
        bank.close()
        db.close()
        output.save_results(results)


def document_service(db, account_id):
    profile_id = db.get_account_info(account_id)['profile_id']
    return PennyService(db, account_id, DocumentPipeline(db, profile_id))


def run(config_path, service_factory=document_service, agent_factory=None, decider_factory=ProactiveDecision,
        last_day=None):
    config = load_config(config_path)
    if config["mode"] != "simulation":
        raise ValueError("Simulation requires mode: simulation")
    if last_day is not None:
        config["simulation"]["last_day"] = last_day

    scenario = load_scenario(config["simulation"])
    output = RunOutput(resolve(config["paths"]["output"]))

    with output.capture_terminal():
        print(f"Simulation output: {output.path}", flush=True)
        return _execute_run(config, scenario, output, service_factory, agent_factory, decider_factory)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run one simulation scenario (no Telegram).")
    parser.add_argument("--config", default="config/simulation_profile_A.yml")
    parser.add_argument("--agent", choices=("model", "none"), default="model",
                        help="none: messages are not sent to the LLM; scenario reminders and preferences "
                             "are applied as simulated tool calls")
    parser.add_argument("--decisions", choices=("model", "scripted"), default="model",
                        help="scripted: proactive wakes select every candidate without the LLM (repeatable)")
    parser.add_argument("--last-day", type=int, help="stop after this simulated day (short runs)")
    args = parser.parse_args()

    run(args.config,
        agent_factory=None if args.agent == "model" else (lambda config, tools: None),
        decider_factory=ProactiveDecision if args.decisions == "model" else (lambda config: ScriptedDecision()),
        last_day=args.last_day)
