"""Check a finished 90-day run against the independent ground truth.

Run from the project root:

    python -m simulation.evaluation.check_run output/<run_A> output/<run_B> [--json output/run_checks.json]

Each check reads only the run folder (`events.json`, `state.db`, `config.yml`) and
`datasets/references/expected_results.json`, and reports PASS, FAIL or SKIP with the evidence:

- balances: every `expected_balance_cents` check of the scenario;
- cash_imports: imported, skipped and rejected rows of each cash file;
- category_totals: income, spending by category and withdrawals of each simulated month in `state.db`;
- documents: extraction route, fields before review, confirmed record, malformed file rejected;
- wakes: number and times of wakes, pause respected;
- stale_data: no financial candidate on a bank-outage day, data recovered the next day;
- thresholds: each budget threshold becomes a candidate on the expected day, never earlier;
- no_duplicates: no event identity is selected or delivered twice; repeated manual candidates count once;
- reminders: delivered once, at the expected wake (also when the model is unavailable or after a pause);
- deliveries: every outgoing message is recorded as sent, with nothing left uncertain;
- decisions: no proactive decision fails (`error`) except on a model outage day;
- unexpected_errors: no event ends with an error the scenario did not expect.

With `--decisions model` the selection and wording are the model's own: `thresholds`
then checks only that candidates were offered, not that the model chose to send them.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sqlite3

import yaml

ROOT = Path(__file__).resolve().parents[2]
TRUTH = ROOT / "simulation" / "datasets" / "references" / "expected_results.json"


def load(run_dir: Path) -> tuple[str, list[dict], dict]:
    config = yaml.safe_load((run_dir / "config.yml").read_text(encoding="utf-8"))
    events = json.loads((run_dir / "events.json").read_text(encoding="utf-8"))
    events = events if isinstance(events, list) else events.get("events", [])
    return config["simulation"]["profile"], events, config


def result(name: str, passed: bool | None, evidence) -> dict:
    return {"check": name, "status": "SKIP" if passed is None else "PASS" if passed else "FAIL", "evidence": evidence}


def check_balances(events):
    checks = [e for e in events if "expected_balance_cents" in e]
    failed = [{k: e.get(k) for k in ("day", "type", "input", "expected_balance_cents", "actual_balance_cents")}
              for e in checks if not e.get("passed")]
    return result("balances", not failed, {"checked": len(checks), "failed": failed})


def check_cash(events):
    imports = [e for e in events if "import_evaluation" in e]
    failed = [{"day": e["day"], **e["import_evaluation"]} for e in imports if not e["import_evaluation"]["passed"]]
    # SKIP when no cash file falls in the days that were run (a short run).
    return result("cash_imports", None if not imports else not failed, {"files": len(imports), "failed": failed})


def check_savings(run_dir, events, truth, last_day):
    expected = [item for item in truth['timeline'].get('savings_actions', []) if item['day'] <= last_day]
    if not expected:
        return result('savings', None, 'no savings actions scheduled in this run')
    actual = [event for event in events if 'expected_savings' in event]
    failures = [{'day': event['day'], 'expected': event.get('expected_savings'),
                 'actual': event.get('actual_savings'), 'response': event.get('response'),
                 'error': event.get('error')} for event in actual if not event.get('savings_passed')]
    if [event['day'] for event in actual] != [item['day'] for item in expected]:
        failures.append({'problem': 'missing or unexpected savings actions',
                         'expected_days': [item['day'] for item in expected],
                         'actual_days': [event['day'] for event in actual]})
    for event, item in zip(actual, expected):
        wanted = {key: item[key] for key in ('balance_cents', 'transfer_count', 'account_balance_cents', 'response_contains')}
        if event.get('expected_savings') != wanted:
            failures.append({'day': event['day'], 'problem': 'scenario expectation differs from independent truth'})
    with closing(sqlite3.connect(run_dir / 'bank.db')) as bank, closing(sqlite3.connect(run_dir / 'state.db')) as local:
        bank_rows = bank.execute('SELECT transfer_id, account_id, posted_at, amount_cents FROM savings_transfers ORDER BY transfer_id').fetchall()
        local_rows = local.execute('SELECT transfer_id, account_id, posted_at, amount_cents FROM savings_transfers ORDER BY transfer_id').fetchall()
    if bank_rows != local_rows or len(bank_rows) != expected[-1]['transfer_count']:
        failures.append({'problem': 'bank/local transfer histories differ or contain unexpected transfers',
                         'bank_count': len(bank_rows), 'local_count': len(local_rows),
                         'expected_count': expected[-1]['transfer_count']})
    return result('savings', not failures, {'actions': len(actual), 'failures': failures})


def check_commitments(run_dir, profile, events, truth, last_day, scripted):
    expected = [item for item in truth['timeline'].get('commitments', []) if item['day'] <= last_day]
    if not expected:
        return result('commitments', None, 'no scripted commitments in this run')
    with closing(sqlite3.connect(run_dir / 'state.db')) as connection:
        rows = connection.execute('SELECT id,kind,payload,status FROM user_commitments WHERE account_id=?', (profile,)).fetchall()
    problems, checked = [], []
    for wanted in expected:
        spec = wanted['spec']
        matches = [(ident, json.loads(payload), status) for ident, kind, payload, status in rows
                   if kind == spec['kind'] and all(json.loads(payload).get(k) == v for k, v in spec.items())]
        asked = [event for event in events if event.get('input') == wanted['text'] and event['day'] == wanted['day']]
        if len(matches) != 1 or len(asked) != 1:
            problems.append({'kind': spec['kind'], 'problem': 'request missing or not confirmed', 'matches': len(matches)})
            continue
        ident = matches[0][0]
        wakes = [wake for wake in wakes_of(events) if (wake.get('response') or {}).get('commitment', '').startswith('commitment:' + ident + ':')]
        delivered = [event_id for wake in wakes if any(d.get('status') == 'sent' for d in wake.get('delivery', []))
                     for event_id in (wake.get('response') or {}).get('selected_ids', []) if event_id.startswith('commitment:' + ident + ':')]
        if len(delivered) != len(set(delivered)):
            problems.append({'kind': spec['kind'], 'problem': 'duplicate occurrence'})
        sent_days = {wake['day'] for wake in wakes if any(d.get('status') == 'sent' for d in wake.get('delivery', []))}
        missing_days = [day for day in wanted.get('expected_delivery_days', []) if day <= last_day and day not in sent_days]
        if missing_days:
            problems.append({'kind': spec['kind'], 'problem': 'expected delivery missing', 'days': missing_days})
        if scripted:
            if spec['kind'] == 'report':
                first_day = (date.fromisoformat(spec['due_at'][:10]) - date.fromisoformat(truth['timeline']['start_date'])).days + 1
                if first_day <= last_day and not wakes:
                    problems.append({'kind': 'report', 'problem': 'no due preparation attempt'})
        checked.append({'kind': spec['kind'], 'attempts': len(wakes), 'delivered': len(delivered)})
    return result('commitments', not problems, {'checked': checked, 'problems': problems})


def check_totals(run_dir: Path, profile: str, truth: dict, last_day: int):
    """Recompute each month's totals from state.db and compare them with the ground truth."""
    months = truth["timeline"]["months"]
    # A bank transaction is visible the day after it is posted, so the run ends without the
    # last day's transactions: compare with the months as Penny sees them on the last day.
    if last_day < truth["timeline"]["days"]:
        return result("category_totals", None, "short run: the monthly totals need the full period")
    connection = sqlite3.connect(run_dir / "state.db")
    connection.row_factory = sqlite3.Row
    differences = []
    for month, expected in months.items():
        start, end = expected["start"], expected["end"]
        rows = connection.execute("SELECT kind, category, amount_cents FROM transactions WHERE account_id=? "
                                  "AND posted_at>=? AND posted_at<?", (profile, start, end)).fetchall()
        spent, income, withdrawals = defaultdict(int), 0, 0
        for row in rows:
            if row["kind"] == "income":
                income += row["amount_cents"]
            elif row["kind"] == "withdrawal":
                withdrawals -= row["amount_cents"]
            else:
                spent[row["category"]] -= row["amount_cents"]
        actual = {"income_cents": income, "withdrawals_cents": withdrawals,
                  "spent_by_category": dict(sorted(spent.items()))}
        wanted = expected["as_seen_on_last_day"]
        if actual != wanted:
            differences.append({"month": month, "expected": wanted, "actual": actual})
    connection.close()
    return result("category_totals", not differences, {"months": list(months), "differences": differences})


def check_documents(events):
    """Each bill must take the expected route and match its label before and after review."""
    uploads = [e for e in events if e["type"] == "upload_document"]
    problems = []
    for e in uploads:
        if e.get("expected_error"):
            if not e.get("passed"):
                problems.append({"file": e.get("response"), "problem": "malformed file was not rejected"})
            continue
        evaluation = e.get("document_evaluation") or {}
        if e.get("route_matches") is False:
            problems.append({"day": e["day"], "problem": "route", "expected": e.get("expected_route"),
                             "actual": e.get("extraction_route")})
        if e.get("error") or evaluation.get("status") != "evaluated":
            problems.append({"day": e["day"], "problem": "no proposal", "error": e.get("error"),
                             "evaluation": evaluation.get("reason")})
            continue
        if not evaluation.get("extraction_passed"):
            problems.append({"day": e["day"], "problem": "fields before review", "route": e.get("extraction_route"),
                             "mismatches": evaluation.get("mismatches")})
        if not evaluation.get("final_matches_labels"):
            problems.append({"day": e["day"], "problem": "confirmed record", "error": evaluation.get("review_error")})
    routes = defaultdict(int)
    for e in uploads:
        routes[e.get("extraction_route", "?")] += 1
    return result("documents", bool(uploads) and not problems,
                  {"uploads": len(uploads), "routes": dict(routes), "problems": problems})


def wakes_of(events):
    return [e for e in events if e["type"] == "proactive_wake"]


def check_wakes(events, truth, last_day):
    """Count the wakes of every day, following /proactive changes, and check that pauses hold."""
    wakes = wakes_of(events)
    expected_total = truth["timeline"]["proactive"]["wakes_total"] if last_day == truth["timeline"]["days"] else None
    paused = set(truth["timeline"]["proactive"]["paused_days"])
    delivered_while_paused = [w["day"] for w in wakes if w["day"] in paused and w.get("messages")]
    not_paused = [w["day"] for w in wakes if w["day"] in paused and (w.get("response") or {}).get("status") != "paused"]
    per_day = defaultdict(list)
    for w in wakes:
        per_day[w["day"]].append(w["time"][11:16])
    changes = {c["day"]: c["wakes_per_day"] for c in truth["timeline"]["proactive"]["wakes_per_day_changes"]}
    expected_count, wrong_days = None, []
    # The frequency stays the same until the next day with a change.
    for day in range(1, last_day + 1):
        expected_count = changes.get(day, expected_count)
        if len(per_day[day]) != expected_count:
            wrong_days.append({"day": day, "expected": expected_count, "actual": per_day[day]})
    passed = not wrong_days and not delivered_while_paused and not not_paused and (
        expected_total is None or len(wakes) == expected_total)
    return result("wakes", passed, {"wakes": len(wakes), "expected_total": expected_total,
                                    "wrong_days": wrong_days[:5], "delivered_while_paused": delivered_while_paused,
                                    "paused_days_not_paused": not_paused})


def candidate_ids(wake):
    return (wake.get("response") or {}).get("candidate_ids") or []


def check_stale(events, truth, last_day):
    """On an outage day the sync fails and no finance candidate appears; the next day it recovers."""
    outages = [d for d in truth["timeline"]["bank_outage_days"] if d <= last_day]
    problems = []
    for day in outages:
        finance = [ident for w in wakes_of(events) if w["day"] == day for ident in candidate_ids(w)
                   if ident.startswith("finance:")]
        if finance:
            problems.append({"day": day, "problem": "financial candidates on a stale day", "ids": finance})
        sync = next((e for e in events if e["type"] == "bank_sync" and e["day"] == day), {})
        if not (sync.get("response") or {}).get("errors"):
            problems.append({"day": day, "problem": "outage not recorded in the daily sync"})
        if day + 1 <= last_day:
            after = next((e for e in events if e["type"] == "bank_sync" and e["day"] == day + 1), {})
            if (after.get("response") or {}).get("errors"):
                problems.append({"day": day + 1, "problem": "bank data not recovered"})
    return result("stale_data", None if not outages else not problems, {"outage_days": outages, "problems": problems})


def is_threshold(ident: str, profile: str) -> bool:
    """Budget threshold candidates look like finance:<profile>:<YYYY-MM>:<category>:<threshold>."""
    parts = ident.split(":")
    return len(parts) == 5 and parts[:2] == ["finance", profile] and parts[2] != "report"


def check_thresholds(events, profile, truth, last_day, scripted):
    """A threshold must first appear on its expected day; scripted decisions must also select it."""
    first_seen = {}
    for wake in wakes_of(events):
        for ident in candidate_ids(wake):
            first_seen.setdefault(ident, wake["day"])
    problems, rows = [], []
    for item in truth["timeline"]["threshold_events"]:
        if item["first_candidate_day"] > last_day:
            continue
        ident = f"finance:{item['event_key']}"
        seen = first_seen.get(ident)
        rows.append({"event": ident, "expected_day": item["first_candidate_day"], "first_candidate_day": seen})
        if seen != item["first_candidate_day"]:
            problems.append(rows[-1])
    # A threshold that is not in the ground truth means Penny offered something it should not.
    unexpected = sorted(i for i in first_seen if is_threshold(i, profile)
                        and i[len("finance:"):] not in {t["event_key"] for t in truth["timeline"]["threshold_events"]})
    selected = {i for w in wakes_of(events) for i in (w.get("response") or {}).get("selected_ids") or []}
    not_selected = [r["event"] for r in rows if r["first_candidate_day"] and r["event"] not in selected]
    passed = not problems and not unexpected and (not scripted or not not_selected)
    return result("thresholds", passed, {"events": rows, "unexpected_candidates": unexpected,
                                         "offered_but_not_selected": not_selected})


def check_no_duplicates(events):
    """No event is selected twice, and a manual candidate is offered on one day only."""
    selected = [i for w in wakes_of(events) for i in (w.get("response") or {}).get("selected_ids") or []]
    repeated = sorted({i for i in selected if selected.count(i) > 1})
    manual_days = defaultdict(list)
    for wake in wakes_of(events):
        for ident in candidate_ids(wake):
            if ident.startswith("manual:") and wake["day"] not in manual_days[ident]:
                manual_days[ident].append(wake["day"])
    manual_repeated = {i: days for i, days in manual_days.items() if len(days) > 1}
    return result("no_duplicates", not repeated and not manual_repeated,
                  {"selected_more_than_once": repeated, "manual_candidates_by_day": dict(manual_days)})


def check_reminders(events, truth, last_day):
    """Every due reminder is delivered once, on the expected day and wake."""
    expected = [r for r in truth["timeline"]["reminders"] if r["delivery"] and r["delivery"]["day"] <= last_day]
    if not expected:
        return result("reminders", None, "no reminder due in this run")
    problems = []
    for reminder in expected:
        hits = [(w["day"], w["time"][11:16]) for w in wakes_of(events)
                if any(reminder["description"] in m for m in w.get("messages") or [])]
        wanted = (reminder["delivery"]["day"], reminder["delivery"]["time"])
        if hits != [wanted]:
            problems.append({"reminder": reminder["description"], "expected": wanted, "delivered": hits})
    return result("reminders", not problems, {"expected": len(expected), "problems": problems})


def check_deliveries(events):
    statuses = defaultdict(int)
    for wake in wakes_of(events):
        for item in wake.get("delivery") or []:
            statuses[item.get("status")] += 1
    messages = sum(len(w.get("messages") or []) for w in wakes_of(events))
    return result("deliveries", set(statuses) <= {"sent", "cancelled"} and messages == statuses.get("sent", 0),
                  {"messages": messages, "statuses": dict(statuses)})


def check_decisions(events):
    """A failed proactive decision is expected only on a model outage day (`decision_unavailable`)."""
    outage_days = {e["day"] for e in events if e["type"] == "model_outage"}
    failed = [w["day"] for w in wakes_of(events)
              if (w.get("response") or {}).get("decision") in ("error", "blocked") and w["day"] not in outage_days
              and not ((w.get('response') or {}).get('commitment') and (w.get('response') or {}).get('reason') == 'data_unavailable')]
    waiting = [w['day'] for w in wakes_of(events)
               if (w.get('response') or {}).get('commitment') and (w.get('response') or {}).get('reason') == 'data_unavailable']
    total = sum((w.get("response") or {}).get("status") == "checked" for w in wakes_of(events))
    return result("decisions", not failed, {"wakes_checked": total, "errors": len(failed),
                                            "first_error_days": sorted(set(failed))[:10], "commitment_waiting_for_data": waiting})


def check_errors(events):
    errors = [{"day": e["day"], "type": e["type"], "error": e["error"]} for e in events
              if e.get("error") and not e.get("expected_error")]
    return result("unexpected_errors", not errors, errors[:10])


def check_proactive_delivery(run_dir, profile, events, truth, last_day):
    """Check actual deliveries and exact identities; optional suggestions may be silent."""
    wakes = wakes_of(events)
    offered = {ident for wake in wakes for ident in candidate_ids(wake)}
    sent_outbox_ids = {item['id'] for wake in wakes for item in wake.get('delivery', []) if item.get('status') == 'sent'}
    with closing(sqlite3.connect(run_dir / 'state.db')) as connection:
        rows = connection.execute("SELECT id,event_ids FROM central_outbox WHERE account_id=? AND status='sent'", (profile,)).fetchall()
    delivered = [ident for outbox_id, ids in rows if outbox_id in sent_outbox_ids for ident in json.loads(ids)]
    duplicates = sorted({ident for ident in delivered if delivered.count(ident) > 1})
    return result('proactive_delivery', not duplicates, {
        'offered': len(offered), 'delivered': len(delivered),
        'offered_but_not_delivered': sorted(offered - set(delivered)),
        'duplicate_identities': duplicates})


def check_run(run_dir: Path, truth: dict) -> dict:
    profile, events, config = load(run_dir)
    profile_truth = truth["profiles"][profile]
    last_day = max(e["day"] for e in events)
    scripted = any(w.get("decider") == "ScriptedDecision" for w in wakes_of(events))
    checks = [
        check_balances(events), check_cash(events), check_savings(run_dir, events, profile_truth, last_day), check_commitments(run_dir, profile, events, profile_truth, last_day, scripted), check_totals(run_dir, profile, profile_truth, last_day),
        check_documents(events), check_wakes(events, profile_truth, last_day),
        check_stale(events, profile_truth, last_day), check_thresholds(events, profile, profile_truth, last_day, scripted),
        check_no_duplicates(events), check_reminders(events, profile_truth, last_day), check_deliveries(events),
        check_decisions(events), check_errors(events), check_proactive_delivery(run_dir, profile, events, profile_truth, last_day),
    ]
    return {"run": run_dir.name, "profile": profile, "last_day": last_day, "scripted_decisions": scripted,
            "checks": checks}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("runs", nargs="+")
    parser.add_argument("--json", help="write the detailed results to this file")
    args = parser.parse_args(argv)
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))
    reports = [check_run(Path(run), truth) for run in args.runs]
    for report in reports:
        print(f"Profile {report['profile']} ({report['run']}, days 1-{report['last_day']}, "
              f"{'scripted' if report['scripted_decisions'] else 'model'} decisions)")
        for check in report["checks"]:
            print(f"  {check['status']:<4} {check['check']}")
            if check["status"] == "FAIL":
                print("       " + json.dumps(check["evidence"], ensure_ascii=False)[:600])
    if args.json:
        Path(args.json).write_text(json.dumps(reports, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if all(c["status"] != "FAIL" for r in reports for c in r["checks"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
