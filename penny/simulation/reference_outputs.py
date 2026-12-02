"""Penny ground truth, calculated independently of the generator and of the LLM.

Run from the project root, after `python -m penny.simulation.generate_profiles`:

    python -m penny.simulation.reference_outputs

It reads ONLY the exported files (history CSV, config, demo events, document
candidates) and writes `expected_results.json` and `llm_questions_expected.json`
to `penny/simulation/datasets/`. It imports nothing from the generator, so the expected
numbers do not inherit generation bugs, and it never uses LLM output.

Definitions (data contract v2.0 proposal):
- ranges are [start, end): start included, end excluded;
- spent_cents = -(sum of expense + refund rows): positive when money is spent,
  refunds reduce it and it can become negative; income is never spending;
- income_cents = sum of `income` rows; net_cents = sum of all rows;
- balance = opening_balance_cents + sum of amount_cents with posted_at < date;
- budget level: critical if spent*100 >= limit*critical_pct, warning if
  spent*100 >= limit*warning_pct, otherwise ok (integer arithmetic only);
- threshold event_key: "<profile>:<YYYY-MM>:<category>:<threshold>";
- savings: progress = sum of contributions dated <= as_of_date.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

DATASET_DIR = Path(__file__).resolve().parent / "datasets"
QUESTIONS_FILE = Path(__file__).resolve().parent / "llm_questions.json"
HISTORY_START = "2025-12-01"
HISTORY_END = "2026-12-01"   # excluded
DEMO_MONTH = "2026-12"
SAVINGS_AS_OF = "2026-11-30"


# --------------------------------------------------------------------------- basic functions

def load_transactions_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        row["amount_cents"] = int(row["amount_cents"])
        row["merchant"] = row["merchant"] or None
        row["external_id"] = row["external_id"] or None
    return rows


def in_period(tx: dict, start: str, end: str) -> bool:
    return start <= tx["posted_at"] < end


def month_bounds(month: str) -> tuple[str, str]:
    y, m = int(month[:4]), int(month[5:])
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"{y:04d}-{m:02d}-01", f"{ny:04d}-{nm:02d}-01"


def summarize(transactions: Iterable[dict], start: str, end: str) -> dict:
    """Totals for the period [start, end)."""
    income = spent = count = 0
    spent_by_category: dict[str, int] = defaultdict(int)
    income_by_category: dict[str, int] = defaultdict(int)
    for tx in transactions:
        if not in_period(tx, start, end):
            continue
        count += 1
        if tx["kind"] == "income":
            income += tx["amount_cents"]
            income_by_category[tx["category"]] += tx["amount_cents"]
        else:  # expense (negative) or refund (positive)
            spent -= tx["amount_cents"]
            spent_by_category[tx["category"]] -= tx["amount_cents"]
    return {
        "start": start, "end": end, "transaction_count": count,
        "income_cents": income, "spent_cents": spent, "net_cents": income - spent,
        "spent_by_category": dict(sorted(spent_by_category.items())),
        "income_by_category": dict(sorted(income_by_category.items())),
    }


def balance(opening_cents: int, transactions: Iterable[dict], before: str | None = None) -> int:
    return opening_cents + sum(tx["amount_cents"] for tx in transactions
                               if before is None or tx["posted_at"] < before)


def reached_thresholds(spent: int, limit: int, thresholds: Iterable[int]) -> list[int]:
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


def savings_progress(goal: dict, contributions: Iterable[dict], as_of: str) -> dict:
    mine = [c for c in contributions if c["goal_id"] == goal["goal_id"] and c["date"] <= as_of]
    progress = sum(c["amount_cents"] for c in mine)
    target = goal["target_cents"]
    return {
        "name": goal["name"], "target_cents": target, "progress_cents": progress,
        "remaining_cents": max(target - progress, 0),
        "progress_pct": round(progress * 100 / target, 1),
        "contributions_count": len(mine), "deadline": goal["deadline"], "as_of_date": as_of,
    }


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


# --------------------------------------------------------------------------- per-profile results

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


def profile_results(profile_id: str, config: dict, history: list[dict], demo: list[dict],
                    documents: list[dict]) -> dict:
    opening = config["account"]["opening_balance_cents"]
    warning = config["settings"]["warning_threshold_pct"]
    critical = config["settings"]["critical_threshold_pct"]
    budgets: dict[str, dict[str, int]] = defaultdict(dict)
    for b in config["budgets"]:
        budgets[b["month"]][b["category"]] = b["limit_cents"]

    months, budget_status, alerts_by_month, history_keys = {}, {}, {}, []
    running = opening
    for month in _months(HISTORY_START, HISTORY_END):
        start, end = month_bounds(month)
        summary = summarize(history, start, end)
        running += summary["net_cents"]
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

    closing = balance(opening, history, HISTORY_END)

    # Demo: events injected one at a time, in file order
    demo_steps, notified, injected = [], [], []
    for tx in demo:
        injected.append(tx)
        month = tx["posted_at"][:7]
        start, end = month_bounds(month)
        spent = summarize(injected, start, end)["spent_by_category"].get(tx["category"], 0)
        entry = budget_entry(spent, budgets[month][tx["category"]], warning, critical)
        keys = [event_key(profile_id, month, tx["category"], t) for t in entry["thresholds_reached"]]
        fresh = new_alerts(keys, notified)
        notified += fresh
        demo_steps.append({
            "transaction_id": tx["transaction_id"], "posted_at": tx["posted_at"],
            "amount_cents": tx["amount_cents"], "category": tx["category"],
            "balance_after_cents": closing + sum(t["amount_cents"] for t in injected),
            "budget": entry, "new_alerts": fresh,
            "new_alerts_on_repeated_polling": new_alerts(keys, notified),
        })

    latest_bills: dict[str, dict] = {}
    for doc in sorted((d for d in documents if d["profile_id"] == profile_id), key=lambda d: d["issue_date"]):
        latest_bills[doc["service_type"]] = {k: doc[k] for k in (
            "transaction_id", "vendor", "amount_cents", "issue_date", "due_date",
            "billing_period_start", "billing_period_end")}

    savings = {g["goal_id"]: savings_progress(g, config["savings_contributions"], SAVINGS_AS_OF)
               for g in config["savings_goals"]}

    return {
        "opening_balance_cents": opening,
        "closing_balance_cents": closing,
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
        "savings": savings,
        "min_daily_balance": min_balance,
        "derived": {
            "lowest_income_month": min(months, key=lambda m: months[m]["income_cents"]),
            "highest_spent_month": max(months, key=lambda m: months[m]["spent_cents"]),
            "months_with_critical_budget": [m for m, a in alerts_by_month.items() if a["critical"]],
            "months_with_negative_net": [m for m, s in months.items() if s["net_cents"] < 0],
        },
        "demo": {"month": DEMO_MONTH, "steps": demo_steps,
                 "final_balance_cents": demo_steps[-1]["balance_after_cents"] if demo_steps else closing},
        "documents": {"latest_bill_by_service": latest_bills},
    }


def expected_results(data_dir: Path = DATASET_DIR) -> dict:
    manifest = json.loads((data_dir / "profiles_manifest.json").read_text(encoding="utf-8"))
    documents = json.loads((data_dir / "document_candidates.json").read_text(encoding="utf-8"))
    profiles = {}
    for profile_id in sorted(manifest["profiles"]):
        config = json.loads((data_dir / f"profile_{profile_id}_config.json").read_text(encoding="utf-8"))
        history = load_transactions_csv(data_dir / f"profile_{profile_id}.csv")
        demo = load_transactions_csv(data_dir / f"demo_events_{profile_id}.csv")
        profiles[profile_id] = profile_results(profile_id, config, history, demo, documents)
    return {
        "generated_by": "penny/simulation/reference_outputs.py",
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

    results = expected_results(args.data)
    (args.data / "expected_results.json").write_text(json_text(results), encoding="utf-8", newline="\n")
    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    (args.data / "llm_questions_expected.json").write_text(
        json_text(resolve_questions(results, questions)), encoding="utf-8", newline="\n")
    for pid, p in results["profiles"].items():
        print(f"Profile {pid}: closing balance {p['closing_balance_cents'] / 100:.2f} EUR, "
              f"lowest balance {p['min_daily_balance']['balance_cents'] / 100:.2f} EUR, "
              f"months with a critical budget {p['derived']['months_with_critical_budget']}")


if __name__ == "__main__":
    main()
