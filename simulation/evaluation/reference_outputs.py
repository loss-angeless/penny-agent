"""Penny ground truth, calculated independently of the generator and of the LLM.

Run from the project root, after `generate_profiles` and `generate_documents`:

    python -m simulation.evaluation.reference_outputs

It reads ONLY exported or hand-written files (history and timeline CSV, config, cash
files and their upload days, the document manifest, `scenario_plan.json` and
`llm_questions.json`) and writes `expected_results.json` and
`llm_questions_expected.json` to `simulation/datasets/references/`. It imports nothing from the
generator or from Penny, so the expected numbers do not inherit their bugs, and it
never uses LLM output.

Definitions (data contract v2.0 proposal):
- ranges are [start, end): start included, end excluded;
- spent_cents = -(sum of expense + refund rows): positive when money is spent,
  refunds reduce it and it can become negative; income is never spending;
- income_cents = sum of `income` rows; net_cents = income minus net spending;
- withdrawals are shown separately and are not expenses;
- bank balance = opening balance plus bank transactions before the date; cash expenses do not debit the bank;
- cash files may contain expenses only: a file with any other kind is rejected whole; a row with an
  unknown category or a non-negative amount is an error and the other rows are still imported; a
  repeated identical row is skipped; a reused ID with different data is an error (conflict);
- what Penny sees on day d: bank rows synchronized through the previous day (a bank outage day keeps
  the previous day's data and makes it stale) plus cash rows uploaded up to day d;
- a paused proactive cycle collects no candidates, so a threshold reached only during a pause,
  in a month that ends before the resume, is never offered (listed separately);
- budget level: critical if spent*100 >= limit*critical_pct, warning if
  spent*100 >= limit*warning_pct, otherwise ok (integer arithmetic only);
- threshold event_key: "<profile>:<YYYY-MM>:<category>:<threshold>"; during the simulation a
  threshold can become a candidate only for the current month and not on a stale (bank outage) day;
- wakes: N evenly spaced from 09:00 to 21:00 (15:00 if N = 1); a reminder is delivered at the first
  wake at or after its due time on a day when proactive messages are enabled.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATASET_DIR = Path(__file__).resolve().parents[1] / "datasets"
QUESTIONS_FILE = Path(__file__).resolve().parent / "llm_questions.json"
PLAN_FILE = Path(__file__).resolve().parents[1] / "generation" / "scenario_plan.json"
CATEGORIES_FILE = ROOT / "penny" / "resources" / "categories.json"
HISTORY_START = "2025-12-01"
HISTORY_END = "2026-12-01"   # excluded


# --------------------------------------------------------------------------- basic functions

def load_transactions_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        row["amount_cents"] = int(row["amount_cents"])
        row["merchant"] = row["merchant"] or None
        row["external_id"] = row["external_id"] or None
        row["category"] = row["category"] or None
    return rows


def load_rows(path: Path) -> list[dict]:
    if path.suffix == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    return load_transactions_csv(path)


def in_period(tx: dict, start: str, end: str) -> bool:
    return start <= tx["posted_at"] < end


def month_bounds(month: str) -> tuple[str, str]:
    y, m = int(month[:4]), int(month[5:])
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"{y:04d}-{m:02d}-01", f"{ny:04d}-{nm:02d}-01"


def summarize(transactions: Iterable[dict], start: str, end: str) -> dict:
    """Totals for the period [start, end)."""
    income = spent = withdrawals = count = 0
    spent_by_category: dict[str, int] = defaultdict(int)
    income_by_category: dict[str, int] = defaultdict(int)
    for tx in transactions:
        if not in_period(tx, start, end):
            continue
        count += 1
        if tx["kind"] == "income":
            income += tx["amount_cents"]
            income_by_category[tx["category"]] += tx["amount_cents"]
        elif tx["kind"] == "withdrawal":
            withdrawals -= tx["amount_cents"]
        else:  # expense (negative) or refund (positive)
            spent -= tx["amount_cents"]
            spent_by_category[tx["category"]] -= tx["amount_cents"]
    return {
        "start": start, "end": end, "transaction_count": count,
        "income_cents": income, "spent_cents": spent, "withdrawals_cents": withdrawals, "net_cents": income - spent,
        "spent_by_category": dict(sorted(spent_by_category.items())),
        "income_by_category": dict(sorted(income_by_category.items())),
    }


def balance(opening_cents: int, transactions: Iterable[dict], before: str | None = None) -> int:
    return opening_cents + sum(tx["amount_cents"] for tx in transactions
                               if tx.get('source') not in ('csv', 'json')
                               and (before is None or tx["posted_at"] < before))


def reached_thresholds(spent: int, limit: int, thresholds: Iterable[int]) -> list[int]:
    # Compare spent*100 with limit*t instead of a float percentage, so 80% is exact.
    return [t for t in sorted(thresholds) if spent * 100 >= limit * t]


def budget_entry(spent: int, limit: int, warning: int, critical: int) -> dict:
    reached = reached_thresholds(spent, limit, (warning, critical))
    level = "critical" if critical in reached else "warning" if warning in reached else "ok"
    return {
        "limit_cents": limit, "spent_cents": spent, "remaining_cents": limit - spent,
        "used_pct": round(spent * 100 / limit, 1) if limit else None,
        "level": level, "thresholds_reached": reached,
    }


def event_key(profile_id: str, month: str, category: str, threshold: int) -> str:
    return f"{profile_id}:{month}:{category}:{threshold}"


def new_alerts(reached_keys: Iterable[str], previous_keys: Iterable[str]) -> list[str]:
    """Alerts to send now: thresholds reached that were not already notified."""
    previous = set(previous_keys)
    return [key for key in reached_keys if key not in previous]


def simulate_import(existing_keys: set[tuple[str, str]], rows: Iterable[dict]) -> dict:
    """Expected import behavior: deduplicate on (account_id, external_id)."""
    imported = skipped = 0
    for row in rows:
        key = (row["account_id"], row["external_id"])
        if key in existing_keys:
            skipped += 1
        else:
            existing_keys.add(key)
            imported += 1
    return {"imported": imported, "skipped_duplicates": skipped}


def _months(start: str, end: str) -> list[str]:
    months, current = [], start[:7]
    while month_bounds(current)[0] < end:
        months.append(current)
        current = month_bounds(current)[1][:7]
    return months


def _weeks(start: str, end: str) -> list[tuple[str, str]]:
    weeks, current, stop = [], date.fromisoformat(start), date.fromisoformat(end)
    while current < stop:
        week_end = min(current + timedelta(days=7), stop)
        weeks.append((current.isoformat(), week_end.isoformat()))
        current = week_end
    return weeks


def wake_times(count: int) -> list[time]:
    """Evenly spaced wakes from 09:00 to 21:00, written from the shared overview."""
    if count == 1:
        return [time(15, 0)]
    minutes = [9 * 60 + i * 12 * 60 // (count - 1) for i in range(count)]
    return [time(value // 60, value % 60) for value in minutes]


# --------------------------------------------------------------------------- 12-month history

def history_results(profile_id: str, config: dict, history: list[dict], documents: list[dict]) -> dict:
    opening = config["account"]["opening_balance_cents"]
    warning = config["settings"]["warning_threshold_pct"]
    critical = config["settings"]["critical_threshold_pct"]
    budgets = budget_limits(config)

    months, budget_status, alerts_by_month, history_keys = {}, {}, {}, []
    running = opening
    for month in _months(HISTORY_START, HISTORY_END):
        start, end = month_bounds(month)
        summary = summarize(history, start, end)
        running += summary["net_cents"] - summary["withdrawals_cents"]
        summary["end_balance_cents"] = running
        months[month] = summary
        status = {}
        for category, limit in sorted(budgets.get(month, {}).items()):
            entry = budget_entry(summary["spent_by_category"].get(category, 0), limit, warning, critical)
            status[category] = entry
            history_keys += [event_key(profile_id, month, category, t) for t in entry["thresholds_reached"]]
        budget_status[month] = status
        alerts_by_month[month] = {
            "warning": [c for c, e in status.items() if e["level"] == "warning"],
            "critical": [c for c, e in status.items() if e["level"] == "critical"],
        }

    # Lowest end-of-day balance in the history
    daily: dict[str, int] = defaultdict(int)
    for tx in history:
        daily[tx["posted_at"]] += tx["amount_cents"]
    current, min_balance = opening, {"date": None, "balance_cents": opening}
    for day in sorted(daily):
        current += daily[day]
        if current < min_balance["balance_cents"]:
            min_balance = {"date": day, "balance_cents": current}

    # Bills paid before the simulation: what Penny knows after the day-2 and day-3 uploads.
    latest_bills: dict[str, dict] = {}
    paid_before = sorted((d for d in documents if d["profile_id"] == profile_id and d["due_date"] < HISTORY_END),
                         key=lambda d: d["issue_date"])
    for doc in paid_before:
        latest_bills[doc["service_type"]] = {k: doc[k] for k in (
            "transaction_id", "vendor", "amount_cents", "issue_date", "due_date",
            "billing_period_start", "billing_period_end")}

    return {
        "opening_balance_cents": opening,
        "closing_balance_cents": balance(opening, history, HISTORY_END),
        "closing_balance_as_of": HISTORY_END,
        "transaction_count": len(history),
        "totals": summarize(history, HISTORY_START, HISTORY_END),
        "months": months,
        "weeks": {start: {**summarize(history, start, end), "partial": end != (
            date.fromisoformat(start) + timedelta(days=7)).isoformat()}
            for start, end in _weeks(HISTORY_START, HISTORY_END)},
        "budget_status": budget_status,
        "budget_alerts_by_month": alerts_by_month,
        "threshold_events_history": history_keys,
        "min_daily_balance": min_balance,
        "derived": {
            "lowest_income_month": min(months, key=lambda m: months[m]["income_cents"]),
            "highest_spent_month": max(months, key=lambda m: months[m]["spent_cents"]),
            "months_with_critical_budget": [m for m, a in alerts_by_month.items() if a["critical"]],
            "months_with_negative_net": [m for m, s in months.items() if s["net_cents"] < 0],
        },
        "documents": {"latest_bill_by_service": latest_bills},
    }


def budget_limits(config: dict) -> dict[str, dict[str, int]]:
    budgets: dict[str, dict[str, int]] = defaultdict(dict)
    for b in config["budgets"]:
        budgets[b["month"]][b["category"]] = b["limit_cents"]
    return budgets


# --------------------------------------------------------------------------- cash uploads

def expense_categories() -> set[str]:
    return {c["category"] for c in json.loads(CATEGORIES_FILE.read_text(encoding="utf-8")) if c["type"] == "expense"}


def cash_imports(profile_id: str, uploads: list[dict], root: Path = ROOT) -> tuple[list[dict], list[dict]]:
    """Expected result of each cash upload, in upload order; returns imported rows and outcomes."""
    categories = expense_categories()
    stored: dict[str, dict] = {}
    imported_rows, outcomes = [], []
    for upload in sorted((u for u in uploads if u["profile_id"] == profile_id), key=lambda u: u["day"]):
        path = root / upload["file"]
        rows = load_rows(path)
        channel = path.suffix.lstrip(".")
        outcome = {"day": upload["day"], "file": upload["file"], "imported": 0, "skipped_duplicates": 0,
                   "error_rows": []}
        if any(row["kind"] != "expense" for row in rows):
            outcome["status"] = "rejected"
            outcomes.append(outcome)
            continue
        outcome["status"] = "processed"
        for number, row in enumerate(rows, start=1):
            row = {**row, "source": channel}
            if (row["category"] not in categories or row["amount_cents"] >= 0
                    or row["account_id"] != profile_id):
                outcome["error_rows"].append(number)
                continue
            previous = stored.get(row["transaction_id"])
            if previous is not None:
                if previous == row:
                    outcome["skipped_duplicates"] += 1
                else:
                    outcome["error_rows"].append(number)
                continue
            stored[row["transaction_id"]] = row
            imported_rows.append({**row, "visible_day": upload["day"]})
            outcome["imported"] += 1
        outcomes.append(outcome)
    return imported_rows, outcomes


# --------------------------------------------------------------------------- 90-day timeline

class Timeline:
    """What Penny should see on each simulated day of one profile."""

    def __init__(self, profile_id: str, config: dict, history: list[dict], timeline: list[dict],
                 cash: list[dict], bills: list[dict], plan: dict) -> None:
        self.profile_id, self.config = profile_id, config
        self.history, self.timeline, self.cash, self.bills = history, timeline, cash, bills
        self.start = date.fromisoformat(plan["start_date"])
        self.days = plan["duration_days"]
        profile_plan = plan["profiles"][profile_id]
        self.savings_actions = profile_plan.get('savings_actions', [])
        self.outages = set(profile_plan["bank_outage_days"])
        self.limits = budget_limits(config)
        self.warning = config["settings"]["warning_threshold_pct"]
        self.critical = config["settings"]["critical_threshold_pct"]
        self.cutoff: dict[int, date] = {}
        cutoff = self.start - timedelta(days=1)       # the history is loaded before day 1
        for day in range(1, self.days + 1):
            # On an outage day the sync fails, so Penny keeps the data of the day before.
            if day not in self.outages:
                cutoff = self.date(day) - timedelta(days=1)
            self.cutoff[day] = cutoff

    def date(self, day: int) -> date:
        return self.start + timedelta(days=day - 1)

    def visible(self, day: int) -> list[dict]:
        limit = self.cutoff[day].isoformat()
        bank = self.history + [tx for tx in self.timeline if tx["posted_at"] <= limit]
        return bank + [row for row in self.cash if row["visible_day"] <= day]

    def savings(self, day: int, include_today: bool = True) -> tuple[int, int]:
        completed = [a for a in self.savings_actions if a['outcome'] == 'confirmed'
                     and (a['day'] <= day if include_today else a['day'] < day)]
        total = sum(a['amount_cents'] if a['direction'] == 'deposit' else -a['amount_cents'] for a in completed)
        if total < 0:
            raise ValueError('Savings scenario withdraws more than the pot contains')
        return total, len(completed)

    def balance(self, day: int, include_today: bool = False) -> int:
        saved, _ = self.savings(day, include_today)
        return balance(self.config["account"]["opening_balance_cents"], self.visible(day)) - saved

    def budget(self, day: int) -> dict:
        month = self.date(day).isoformat()[:7]
        start, end = month_bounds(month)
        spent = summarize(self.visible(day), start, end)["spent_by_category"]
        return {category: budget_entry(spent.get(category, 0), limit, self.warning, self.critical)
                for category, limit in sorted(self.limits[month].items())}

    def next_bill_due(self, day: int) -> dict | None:
        today = self.date(day).isoformat()
        known = [b for b in self.bills if b["upload_day"] <= day and b["case"] != "corrupt"
                 and b["labels"]["due_date"] and b["labels"]["due_date"] >= today]
        if not known:
            return None
        bill = min(known, key=lambda b: b["labels"]["due_date"])
        return {k: bill["labels"][k] for k in ("vendor", "service_type", "amount_cents", "due_date")}

    def checkpoint(self, day: int) -> dict:
        """What Penny should be able to answer on that day: balance, month so far, budgets, next bill."""
        month = self.date(day).isoformat()[:7]
        start, end = month_bounds(month)
        visible = self.visible(day)
        return {
            "date": self.date(day).isoformat(), "bank_synced_through": self.cutoff[day].isoformat(),
            "bank_data_stale": day in self.outages, "balance_cents": self.balance(day), "month": month,
            "month_to_date": summarize(visible, start, end),
            "cash_spent_month_cents": -sum(r["amount_cents"] for r in visible
                                           if r.get("source") in ("csv", "json") and in_period(r, start, end)),
            "budget": self.budget(day), "next_bill_due": self.next_bill_due(day),
        }

    def threshold_events(self, schedule: dict[int, dict]) -> tuple[list[dict], list[dict]]:
        """Thresholds offered as candidates (first day), and thresholds reached only while
        proactive messages were paused for a month that ended before the resume (never offered)."""
        first: dict[str, int] = {}
        paused: dict[str, int] = {}
        for day in range(1, self.days + 1):
            if day in self.outages:
                continue
            month = self.date(day).isoformat()[:7]
            for category, entry in self.budget(day).items():
                for threshold in entry["thresholds_reached"]:
                    key = event_key(self.profile_id, month, category, threshold)
                    if schedule[day]["enabled"]:
                        first.setdefault(key, day)
                    else:
                        paused.setdefault(key, day)
        offered = [{"event_key": key, "first_candidate_day": day, "date": self.date(day).isoformat()}
                   for key, day in sorted(first.items(), key=lambda item: (item[1], item[0]))]
        missed = [{"event_key": key, "reached_on_day": day, "date": self.date(day).isoformat(),
                   "reason": "reached while proactive messages were paused; the month ended before the resume"}
                  for key, day in sorted(paused.items(), key=lambda item: (item[1], item[0])) if key not in first]
        return offered, missed

    def months(self) -> dict:
        """Totals of each simulated month, complete and as Penny sees them on the last day."""
        everything = self.timeline + self.cash
        result = {}
        end_date = (self.start + timedelta(days=self.days)).isoformat()
        for month in _months(self.start.isoformat(), end_date):
            start, end = month_bounds(month)
            summary = summarize(everything, start, end)
            cash_rows = [r for r in self.cash if in_period(r, start, end)]
            summary["cash_spent_cents"] = -sum(r["amount_cents"] for r in cash_rows)
            summary["refunds_cents"] = sum(r["amount_cents"] for r in self.timeline
                                           if r["kind"] == "refund" and in_period(r, start, end))
            summary["budget_status"] = {
                category: budget_entry(summary["spent_by_category"].get(category, 0), limit,
                                       self.warning, self.critical)
                for category, limit in sorted(self.limits[month].items())}
            seen = summarize(self.visible(self.days), start, end)
            summary["as_seen_on_last_day"] = {k: seen[k] for k in ("income_cents", "withdrawals_cents",
                                                                   "spent_by_category")}
            result[month] = summary
        return result


def proactive_schedule(profile_id: str, config: dict, plan: dict) -> dict[int, dict]:
    """Wakes per day and whether delivery is enabled, after that day's commands."""
    wakes = config["autonomy"]["wakes_per_day"]
    enabled = bool(config["autonomy"]["enabled"])
    model_outages = set(plan['profiles'][profile_id]['model_outage_days'])
    commands = {c["day"]: [t.lower() for t in c["texts"]] for c in plan["profiles"][profile_id]["commands"]}
    schedule = {}
    for day in range(1, plan["duration_days"] + 1):
        texts = commands.get(day, [])
        if texts[:2] == ["/proactive", "pause"]:
            enabled = False
        elif texts[:2] == ["/proactive", "enable"]:
            enabled = True
        elif texts[:2] == ["/proactive", "wakes"]:
            wakes = int(texts[2])
        schedule[day] = {"wakes_per_day": wakes, "enabled": enabled, "model_available": day not in model_outages}
    return schedule


def expected_reminders(profile_id: str, questions: list[dict], schedule: dict[int, dict], start: date) -> list[dict]:
    """Each reminder goes out at the first wake at or after its due time, skipping paused or offline days."""
    result = []
    for question in questions:
        tool = question.get("simulated_tool") or {}
        if question["profile"] != profile_id or tool.get("tool") != "create_financial_reminder":
            continue
        due_text = tool["args"]["due_at"]
        due = datetime.fromisoformat(due_text) if "T" in due_text else datetime.combine(date.fromisoformat(due_text), time())
        delivery = None
        for day in range(question["day"], max(schedule) + 1):
            if not schedule[day]["enabled"] or not schedule[day]['model_available']:
                continue
            current = start + timedelta(days=day - 1)
            slot = next((t for t in wake_times(schedule[day]["wakes_per_day"])
                         if datetime.combine(current, t) >= due), None)
            if slot is not None:
                delivery = {"day": day, "date": current.isoformat(), "time": slot.strftime("%H:%M")}
                break
        result.append({"question_id": question["id"], "created_day": question["day"],
                       "description": tool["args"]["description"], "due_at": due.isoformat(),
                       "delivery": delivery})
    return result


def timeline_results(profile_id: str, config: dict, history: list[dict], timeline: list[dict],
                     uploads: list[dict], bills: list[dict], plan: dict, questions: list[dict]) -> dict:
    """Ground truth of one profile's 90 days, read later by build_scenarios and check_run."""
    cash, outcomes = cash_imports(profile_id, uploads)
    view = Timeline(profile_id, config, history, timeline, cash, bills, plan)
    # Checkpoints only on days with a balance check, an upload or a question, not on all 90.
    days = set(plan["extra_checkpoint_days"]) | set(plan["profiles"][profile_id]["balance_check_days"])
    days |= {u["day"] for u in uploads if u["profile_id"] == profile_id}
    days |= {q["day"] for q in questions if q["profile"] == profile_id and q.get("day")}
    schedule = proactive_schedule(profile_id, config, plan)
    offered, missed = view.threshold_events(schedule)
    return {
        "start_date": view.start.isoformat(), "last_date": view.date(view.days).isoformat(),
        "days": view.days,
        "bank_outage_days": sorted(view.outages),
        "daily_balance_cents": {str(day): view.balance(day) for day in range(1, view.days + 1)},
        "checkpoints": {str(day): view.checkpoint(day) for day in sorted(days)},
        "months": view.months(),
        "cash_uploads": outcomes,
        "commitments": plan['profiles'][profile_id].get('commitments', []),
        "savings_actions": [{**action, 'balance_cents': view.savings(action['day'])[0],
                             'transfer_count': view.savings(action['day'])[1],
                             'account_balance_cents': view.balance(action['day'], include_today=True),
                             'response_contains': {'confirmed': 'Transfer completed.',
                                                   'cancelled': 'Savings action cancelled.',
                                                   'insufficient': 'Savings operation could not be completed.'}[action['outcome']]}
                            for action in view.savings_actions],
        "threshold_events": offered,
        "threshold_events_missed_while_paused": missed,
        "proactive": {
            "wakes_total": sum(s["wakes_per_day"] for s in schedule.values()),
            "paused_days": [day for day, s in schedule.items() if not s["enabled"]],
            "wakes_per_day_changes": [{"day": day, "wakes_per_day": s["wakes_per_day"]}
                                      for day, s in schedule.items()
                                      if day == 1 or s["wakes_per_day"] != schedule[day - 1]["wakes_per_day"]],
        },
        "reminders": expected_reminders(profile_id, questions, schedule, view.start),
        "bills": [{"file": b["file"], "upload_day": b["upload_day"], "route": b["route"], "case": b["case"],
                   "due_date": b["labels"]["due_date"], "amount_cents": b["labels"]["amount_cents"]}
                  for b in bills],
        "final_balance_cents": view.balance(view.days),
    }


# --------------------------------------------------------------------------- all profiles

def expected_results(data_dir: Path = DATASET_DIR, questions: list[dict] | None = None,
                     plan: dict | None = None) -> dict:
    manifest = json.loads((data_dir / "profiles" / "profiles_manifest.json").read_text(encoding="utf-8"))
    documents = json.loads((data_dir / "documents" / "document_candidates.json").read_text(encoding="utf-8"))
    bills = json.loads((data_dir / "documents" / "documents_manifest.json").read_text(encoding="utf-8"))["documents"]
    uploads = json.loads((data_dir / "cash" / "cash_uploads.json").read_text(encoding="utf-8"))
    if questions is None:
        questions = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))
    if plan is None:
        plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    profiles = {}
    for profile_id in sorted(manifest["profiles"]):
        config = json.loads((data_dir / "profiles" / f"profile_{profile_id}_config.json").read_text(encoding="utf-8"))
        history = load_transactions_csv(data_dir / "profiles" / f"profile_{profile_id}.csv")
        timeline = load_transactions_csv(data_dir / "profiles" / f"timeline_{profile_id}.csv")
        own_bills = [b for b in bills if b["profile_id"] == profile_id]
        profiles[profile_id] = {
            **history_results(profile_id, config, history, documents),
            "timeline": timeline_results(profile_id, config, history, timeline, uploads, own_bills, plan,
                                         questions),
        }
    return {
        "generated_by": "simulation/evaluation/reference_outputs.py",
        "source_seed": manifest["seed"],
        "source_files_sha256": manifest["files_sha256"],
        "definitions": __doc__.split("Definitions (data contract v2.0 proposal):")[1].strip(),
        "profiles": profiles,
    }


# --------------------------------------------------------------------------- LLM questions

def resolve(results: dict, path: str) -> Any:
    node: Any = results
    for part in path.split("."):
        node = node[part]
    return node


def resolve_questions(results: dict, questions: list[dict]) -> list[dict]:
    return [{**q, "expected_facts": {path: resolve(results, path) for path in q.get("fact_paths", [])}}
            for q in questions]


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, default=DATASET_DIR)
    parser.add_argument("--questions", type=Path, default=QUESTIONS_FILE)
    args = parser.parse_args()

    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    results = expected_results(args.data, questions)
    (args.data / "references" / "expected_results.json").write_text(json_text(results), encoding="utf-8", newline="\n")
    (args.data / "references" / "llm_questions_expected.json").write_text(
        json_text(resolve_questions(results, questions)), encoding="utf-8", newline="\n")
    for pid, p in results["profiles"].items():
        t = p["timeline"]
        print(f"Profile {pid}: balance {p['closing_balance_cents'] / 100:.2f} EUR on day 1, "
              f"{t['final_balance_cents'] / 100:.2f} EUR on day {t['days']}; "
              f"threshold events {[e['event_key'] + '@' + str(e['first_candidate_day']) for e in t['threshold_events']]}")


if __name__ == "__main__":
    main()
