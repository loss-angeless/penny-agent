"""Reproducible generator for Penny's two synthetic profiles (data contract v2.0 proposal).

Run from the project root:

    python -m simulation.generate_profiles --seed 20261201

Profile A: public employee, fixed salary and predictable spending.
Profile B: variable-income worker, low-cash months and budgets that are exceeded.

CSV, JSON and mock bank data are exported from one canonical list per profile, so
they contain the same transactions. The December 2026 demo events are in separate
files and are NOT part of the initial history.
"""
from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import json
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from penny.core.contracts import validate_budget, validate_transaction

GENERATOR_VERSION = "1.0"
DEFAULT_SEED = 20261201
DATASET_DIR = Path(__file__).resolve().parent / "datasets"
PERIOD_START = date(2025, 12, 1)          # included
PERIOD_END = date(2026, 12, 1)            # excluded
DEMO_MONTH = (2026, 12)
DEMO_ID_START = 9001                      # ID block reserved for demo events

CSV_FIELDS = [
    "transaction_id", "account_id", "posted_at", "amount_cents", "currency",
    "description", "merchant", "category", "kind", "source", "external_id",
]
BUDGET_CODES = {"groceries": "ALIM", "transport": "TRAS", "leisure": "TEMP", "shopping": "ACQU"}


# --------------------------------------------------------------------------- helpers

def history_months() -> list[tuple[int, int]]:
    months, y, m = [], PERIOD_START.year, PERIOD_START.month
    while date(y, m, 1) < PERIOD_END:
        months.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


def month_key(y: int, m: int) -> str:
    return f"{y:04d}-{m:02d}"


def month_label(y: int, m: int) -> str:
    return f"{calendar.month_name[m]} {y}"


def add_months(y: int, m: int, delta: int) -> tuple[int, int]:
    index = y * 12 + (m - 1) + delta
    return index // 12, index % 12 + 1


def days_of(y: int, m: int) -> list[date]:
    return [date(y, m, d) for d in range(1, calendar.monthrange(y, m)[1] + 1)]


def cents(rng: random.Random, low: int, high: int, step: int = 1) -> int:
    """Random amount in cents in [low, high], a multiple of `step`."""
    return rng.randint(low // step, high // step) * step


class Ledger:
    """Collects one profile's raw transactions and assigns stable IDs at the end."""

    def __init__(self, profile_id: str) -> None:
        self.profile_id = profile_id
        self.rows: list[dict[str, Any]] = []

    def _add(self, day: date, amount: int, description: str, merchant: str | None,
             category: str, kind: str, document: dict | None = None) -> None:
        if not PERIOD_START <= day < PERIOD_END:
            raise ValueError(f"date outside the history: {day}")
        self.rows.append({
            "posted_at": day, "amount_cents": amount, "description": description,
            "merchant": merchant, "category": category, "kind": kind,
            "_seq": len(self.rows), "_document": document,
        })

    def expense(self, day: date, value: int, description: str, merchant: str | None,
                category: str, document: dict | None = None) -> None:
        self._add(day, -value, description, merchant, category, "expense", document)

    def income(self, day: date, value: int, description: str, merchant: str | None, category: str) -> None:
        self._add(day, value, description, merchant, category, "income")

    def refund(self, day: date, value: int, description: str, merchant: str | None, category: str) -> None:
        self._add(day, value, description, merchant, category, "refund")

    def finalize(self) -> tuple[list[dict], list[dict]]:
        """Sort by date (insertion order on ties) and assign IDs."""
        transactions, documents = [], []
        ordered = sorted(self.rows, key=lambda r: (r["posted_at"], r["_seq"]))
        for number, row in enumerate(ordered, start=1):
            tx = canonical_row(self.profile_id, number, row)
            transactions.append(tx)
            if row["_document"]:
                documents.append({**row["_document"], "transaction_id": tx["transaction_id"],
                                  "profile_id": self.profile_id, "amount_cents": -row["amount_cents"],
                                  "due_date": tx["posted_at"], "vendor": row["merchant"],
                                  "category": row["category"]})
        return transactions, documents


def canonical_row(profile_id: str, number: int, row: dict) -> dict:
    return {
        "transaction_id": f"{profile_id}_TX_{number:04d}",
        "account_id": profile_id,
        "posted_at": row["posted_at"].isoformat(),
        "amount_cents": row["amount_cents"],
        "currency": "EUR",
        "description": row["description"],
        "merchant": row["merchant"],
        "category": row["category"],
        "kind": row["kind"],
        "source": "mock_bank",
        "external_id": f"BANK_{profile_id}_{number:04d}",
    }


# --------------------------------------------------------------------------- shared building blocks

def utility_bills(ledger: Ledger, rng: random.Random, y: int, m: int, plan: dict) -> None:
    """Bimonthly/quarterly bills paid on the due date; each one is a document candidate."""
    for service, spec in plan.items():
        if m not in spec["ranges"]:
            continue
        low, high = spec["ranges"][m]
        paid = date(y, m, rng.randint(16, 22))
        start_y, start_m = add_months(y, m, -spec["months_covered"])
        document = {
            "service_type": service,
            "document_type": "bill",
            "issue_date": (paid - timedelta(days=20)).isoformat(),
            "billing_period_start": f"{start_y:04d}-{start_m:02d}-01",
            "billing_period_end": f"{y:04d}-{m:02d}-01",
        }
        ledger.expense(paid, cents(rng, low, high), f"{spec['label']} {month_label(y, m)}",
                       spec["vendor"], "utilities", document)


def groceries(ledger: Ledger, rng: random.Random, y: int, m: int, big: tuple[int, int],
              small: tuple[int, int], p_small: float, merchants: list[str]) -> None:
    for day in days_of(y, m):
        if day.weekday() == 5:      # Saturday: main shop
            ledger.expense(day, cents(rng, *big), "Grocery shopping", rng.choice(merchants), "groceries")
        elif day.weekday() == 2 and rng.random() < p_small:   # Wednesday: small shop
            ledger.expense(day, cents(rng, *small), "Quick grocery run", rng.choice(merchants), "groceries")


LEISURE = [
    ("Restaurant dinner", "Trattoria Demo", (2500, 5500)),
    ("Cinema", "Cinema Demo", (900, 1600)),
    ("Drinks", "Central Bar", (600, 1500)),
    ("Concert", "Ticket Office Demo", (2500, 4500)),
    ("Pizzeria", "Pizzeria Demo", (1500, 3000)),
]
PURCHASES = [
    ("Clothing", "Clothing Demo", (2000, 7000)),
    ("Books", "Bookshop Demo", (1200, 3500)),
    ("Household items", "Home Store Demo", (1500, 6000)),
    ("Electronics", "Electronics Demo", (2500, 9000)),
]


def random_events(ledger: Ledger, rng: random.Random, y: int, m: int, catalogue: list, count: int,
                  category: str) -> None:
    days = days_of(y, m)
    for _ in range(count):
        description, merchant, (low, high) = rng.choice(catalogue)
        ledger.expense(rng.choice(days), cents(rng, low, high, 10), description, merchant, category)


def pharmacy(ledger: Ledger, rng: random.Random, y: int, m: int, probability: float) -> None:
    if rng.random() < probability:
        ledger.expense(rng.choice(days_of(y, m)), cents(rng, 800, 3500, 10), "Pharmacy", "Pharmacy Demo", "health")


def budgets_for(profile_id: str, limits: dict[str, int], overrides: dict[tuple[str, str], int]) -> list[dict]:
    rows = []
    for y, m in history_months() + [DEMO_MONTH]:
        key = month_key(y, m)
        for category, limit in limits.items():
            rows.append({
                "budget_id": f"{profile_id}_BUD_{y:04d}_{m:02d}_{BUDGET_CODES[category]}",
                "profile_id": profile_id,
                "month": key,
                "category": category,
                "limit_cents": overrides.get((key, category), limit),
            })
    return rows


def proactive_defaults():
    return {'report': {'enabled': 1, 'weekly_limit': 2, 'frequency_days': 7},
            'budget': {'enabled': 1, 'weekly_limit': 3, 'warning_pct': 80, 'critical_pct': 100},
            'documents': {'enabled': 1, 'weekly_limit': 2, 'frequency_days': 7}}


def settings_for(profile_id: str) -> dict:
    return {
        "profile_id": profile_id, "telegram_chat_id": None, "report_frequency_days": 7,
        "warning_threshold_pct": 80, "critical_threshold_pct": 100, "notifications_enabled": True,
    }


# --------------------------------------------------------------------------- profile A

A_UTILITIES = {
    "electricity": {"label": "Electricity bill", "vendor": "Power Demo", "months_covered": 2,
                    "ranges": {m: (6800, 9500) for m in (1, 3, 5, 7, 9, 11)}},
    "gas": {"label": "Gas bill", "vendor": "Gas Demo", "months_covered": 2,
            "ranges": {12: (14000, 17000), 2: (15000, 18000), 4: (8500, 10500),
                       6: (3200, 4500), 8: (2800, 4000), 10: (6000, 7500)}},
    "water": {"label": "Water bill", "vendor": "Water Demo", "months_covered": 3,
              "ranges": {m: (4500, 5600) for m in (3, 6, 9, 12)}},
}
A_GROCERS = ["Conad", "Coop", "Lidl", "Esselunga"]


def profile_a(rng: random.Random) -> tuple[dict, list[dict], list[dict]]:
    ledger = Ledger("A")
    for y, m in history_months():
        label = month_label(y, m)
        ledger.income(date(y, m, 27), 200000, f"{label} salary", "Public employer", "salary")
        ledger.expense(date(y, m, 5), 65000, f"{label} rent", "Landlord", "housing")
        ledger.expense(date(y, m, 2), 3500, f"{label} bus pass", "City Transit", "transport")
        ledger.expense(date(y, m, 3), 3900, "Gym membership", "Gym Demo", "subscriptions")
        ledger.expense(date(y, m, 10), 2990, "Home internet", "Fiber Demo", "subscriptions")
        ledger.expense(date(y, m, 15), 1299, "Video streaming", "Stream Demo", "subscriptions")
        ledger.expense(date(y, m, 28), 150, "Account fee", "Bank Demo", "other")
        utility_bills(ledger, rng, y, m, A_UTILITIES)
        groceries(ledger, rng, y, m, big=(3800, 6200), small=(1200, 2600), p_small=0.6, merchants=A_GROCERS)
        for _ in range(rng.randint(0, 2)):
            ledger.expense(rng.choice(days_of(y, m)), cents(rng, 1500, 4500, 10), "Train ticket",
                           "Rail Demo", "transport")
        random_events(ledger, rng, y, m, LEISURE, rng.randint(3, 5), "leisure")
        pharmacy(ledger, rng, y, m, 0.4)
        if rng.random() < 0.5:
            random_events(ledger, rng, y, m, PURCHASES, 1, "shopping")

    # Fixed key events (not random)
    ledger.income(date(2025, 12, 15), 180000, "13th-month salary 2025", "Public employer", "salary")
    ledger.expense(date(2025, 12, 20), 11000, "Christmas gifts", "Various shops", "shopping")
    ledger.expense(date(2026, 2, 14), 3990, "Jacket", "Clothing Demo", "shopping")
    ledger.refund(date(2026, 3, 4), 3990, "Jacket return", "Clothing Demo", "shopping")
    ledger.expense(date(2026, 4, 16), 32000, "Dentist (unexpected)", "Dental Clinic Demo", "health")
    ledger.income(date(2026, 7, 27), 31200, "Tax refund (730)", "Public employer", "other_income")
    ledger.expense(date(2026, 8, 8), 42000, "Holiday accommodation", "Holiday Rental Demo", "leisure")
    # Two identical, legitimate expenses on the same day: they must NOT be deduplicated.
    ledger.expense(date(2026, 10, 10), 120, "Coffee", "Central Bar", "leisure")
    ledger.expense(date(2026, 10, 10), 120, "Coffee", "Central Bar", "leisure")
    ledger.expense(date(2026, 11, 27), 8900, "Black Friday headphones", "Electronics Demo", "shopping")
    ledger.refund(date(2026, 11, 29), 1500, "Supermarket refund", "Conad", "groceries")

    transactions, documents = ledger.finalize()
    config = {
        "profile": {"profile_id": "A", "name": "Profile A — Public employee",
                    "employment_type": "public_employee", "expected_monthly_income_cents": 200000},
        "account": {"account_id": "A", "profile_id": "A", "opening_balance_cents": 320000, "currency": "EUR"},
        "settings": settings_for("A"),
        # Planned budget: raised in advance for August (holiday) and December (gifts).
        "budgets": budgets_for("A", {"groceries": 36000, "transport": 12000, "leisure": 20000,
                                     "shopping": 15000},
                               {("2026-08", "leisure"): 65000, ("2025-12", "shopping"): 25000,
                                ("2026-12", "shopping"): 25000}),
        "savings_goals": [{"goal_id": "A_GOAL_001", "profile_id": "A", "name": "Emergency fund",
                           "target_cents": 360000, "deadline": "2027-11-30"}],
        "savings_contributions": [
            {"contribution_id": f"A_CONT_{i:03d}", "goal_id": "A_GOAL_001",
             "date": f"2026-{m:02d}-28", "amount_cents": 20000}
            for i, m in enumerate(range(1, 12), start=1)
        ],
    }
    config['proactive'] = proactive_defaults()
    return config, transactions, documents


# --------------------------------------------------------------------------- profile B

B_UTILITIES = {
    "electricity": {"label": "Electricity bill", "vendor": "Power Demo", "months_covered": 2,
                    "ranges": {m: (5200, 7200) for m in (1, 3, 5, 7, 9, 11)}},
    "gas": {"label": "Gas bill", "vendor": "Gas Demo", "months_covered": 2,
            "ranges": {12: (9500, 12000), 2: (10500, 12500), 4: (6000, 7500),
                       6: (2300, 3200), 8: (2000, 2800), 10: (4200, 5300)}},
}
B_GROCERS = ["Lidl", "Eurospin", "Coop", "Local market"]
# Reference monthly invoicing (cents): strong and lean months.
B_INCOME_PLAN = {
    (2025, 12): 210000, (2026, 1): 90000, (2026, 2): 140000, (2026, 3): 105000,
    (2026, 4): 230000, (2026, 5): 190000, (2026, 6): 150000, (2026, 7): 260000,
    (2026, 8): 60000, (2026, 9): 180000, (2026, 10): 220000, (2026, 11): 130000,
}
B_CLIENTS = ["Client Alfa Srl", "Client Beta Snc", "Studio Gamma", "Agency Delta"]
B_LEAN_MONTHS = {(2026, 1), (2026, 8)}


def profile_b(rng: random.Random) -> tuple[dict, list[dict], list[dict]]:
    ledger = Ledger("B")
    invoice = 0
    for y, m in history_months():
        label = month_label(y, m)
        total = round(B_INCOME_PLAN[(y, m)] * rng.uniform(0.92, 1.08) / 100) * 100
        parts = 1 if total < 100000 else rng.randint(2, 3)
        cuts = sorted(rng.sample(range(1, total // 100), parts - 1)) if parts > 1 else []
        bounds = [0] + [c * 100 for c in cuts] + [total]
        for i in range(parts):
            invoice += 1
            ledger.income(date(y, m, rng.randint(5, 28)), bounds[i + 1] - bounds[i],
                          f"Invoice payment no. {invoice}", rng.choice(B_CLIENTS), "salary")
        ledger.expense(date(y, m, 3), 55000, f"{label} room rent", "Landlord", "housing")
        ledger.expense(date(y, m, 6), 999, "Phone top-up", "Mobile Demo", "subscriptions")
        ledger.expense(date(y, m, 10), 2590, "Home internet", "Fiber Demo", "subscriptions")
        ledger.expense(date(y, m, 12), 2440, "Design software (work)", "Cloud Software Demo", "subscriptions")
        utility_bills(ledger, rng, y, m, B_UTILITIES)
        groceries(ledger, rng, y, m, big=(2800, 4800), small=(1000, 2200), p_small=0.6, merchants=B_GROCERS)
        for _ in range(rng.randint(2, 3)):
            ledger.expense(rng.choice(days_of(y, m)), cents(rng, 4000, 6500, 10), "Fuel",
                           "Fuel Station Demo", "transport")
        lean = (y, m) in B_LEAN_MONTHS
        random_events(ledger, rng, y, m, LEISURE, rng.randint(1, 2) if lean else rng.randint(2, 5), "leisure")
        pharmacy(ledger, rng, y, m, 0.3)
        if not lean and rng.random() < 0.4:
            random_events(ledger, rng, y, m, PURCHASES, 1, "shopping")
        if m in (12, 3, 6, 9):
            ledger.expense(date(y, m, 10), 9000, "Accountant (quarterly)", "Accounting Firm Demo", "other")

    # Fixed key events (not random)
    ledger.expense(date(2025, 12, 18), 9000, "Christmas gifts", "Various shops", "shopping")
    ledger.expense(date(2026, 2, 10), 52000, "Annual car insurance", "Insurance Demo", "transport")
    ledger.income(date(2026, 5, 16), 18000, "Used bike sale", "Online marketplace", "other_income")
    ledger.expense(date(2026, 6, 30), 110000, "F24 tax balance and first advance", "Tax Office", "other")
    ledger.expense(date(2026, 8, 5), 2490, "Online order", "Online Shop Demo", "shopping")
    ledger.expense(date(2026, 8, 19), 48000, "Car repair (unexpected)", "Garage Demo", "transport")
    ledger.refund(date(2026, 9, 8), 2490, "Online order return", "Online Shop Demo", "shopping")
    ledger.expense(date(2026, 11, 30), 85000, "F24 second tax advance", "Tax Office", "other")

    transactions, documents = ledger.finalize()
    config = {
        "profile": {"profile_id": "B", "name": "Profile B — Variable-income worker",
                    "employment_type": "freelancer", "expected_monthly_income_cents": 165000},
        "account": {"account_id": "B", "profile_id": "B", "opening_balance_cents": 180000, "currency": "EUR"},
        "settings": settings_for("B"),
        # Same budget every month: B does not plan for one-off expenses.
        "budgets": budgets_for("B", {"groceries": 26000, "transport": 20000, "leisure": 15000,
                                     "shopping": 10000}, {}),
        "savings_goals": [{"goal_id": "B_GOAL_001", "profile_id": "B", "name": "Lean-month buffer",
                           "target_cents": 150000, "deadline": "2026-12-31"}],
        "savings_contributions": [
            {"contribution_id": "B_CONT_001", "goal_id": "B_GOAL_001", "date": "2025-12-20", "amount_cents": 10000},
            {"contribution_id": "B_CONT_002", "goal_id": "B_GOAL_001", "date": "2026-04-28", "amount_cents": 20000},
            {"contribution_id": "B_CONT_003", "goal_id": "B_GOAL_001", "date": "2026-07-29", "amount_cents": 25000},
            {"contribution_id": "B_CONT_004", "goal_id": "B_GOAL_001", "date": "2026-10-28", "amount_cents": 15000},
        ],
    }
    config['proactive'] = proactive_defaults()
    return config, transactions, documents


# --------------------------------------------------------------------------- demo events

# Transactions to inject AFTER startup, in this order, to show a warning (80%) and a critical alert (100%).
DEMO_EVENTS = {
    "A": [
        ("2026-12-02", 15000, "Grocery shopping", "Conad", "groceries"),
        ("2026-12-05", 14500, "Grocery shopping", "Coop", "groceries"),
        ("2026-12-07", 7000, "Quick grocery run", "Lidl", "groceries"),
    ],
    "B": [
        ("2026-12-03", 6000, "Fuel", "Fuel Station Demo", "transport"),
        ("2026-12-05", 10500, "Winter tyre change", "Garage Demo", "transport"),
        ("2026-12-07", 5000, "Fuel", "Fuel Station Demo", "transport"),
    ],
}


def demo_events(profile_id: str) -> list[dict]:
    rows = []
    for offset, (day, value, description, merchant, category) in enumerate(DEMO_EVENTS[profile_id]):
        number = DEMO_ID_START + offset
        rows.append({
            "transaction_id": f"{profile_id}_TX_{number:04d}", "account_id": profile_id, "posted_at": day,
            "amount_cents": -value, "currency": "EUR", "description": description, "merchant": merchant,
            "category": category, "kind": "expense", "source": "mock_bank",
            "external_id": f"BANK_{profile_id}_{number:04d}",
        })
    return rows


# --------------------------------------------------------------------------- generation and export

def generate_profiles(seed: int = DEFAULT_SEED) -> dict[str, dict]:
    """Return config, history, demo events and document candidates for each profile."""
    result = {}
    for offset, (profile_id, builder) in enumerate((("A", profile_a), ("B", profile_b))):
        rng = random.Random(seed * 10 + offset)
        config, transactions, documents = builder(rng)
        result[profile_id] = {"config": config, "transactions": transactions,
                              "demo_events": demo_events(profile_id), "documents": documents}
    return result


def validate_dataset(dataset: dict[str, dict]) -> None:
    """Validate every row with core/contracts.py (raises ValueError on the first error)."""
    for data in dataset.values():
        for row in data["transactions"] + data["demo_events"]:
            validate_transaction(row)
        for budget in data["config"]["budgets"]:
            validate_budget(budget)


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: "" if row[k] is None else row[k] for k in CSV_FIELDS})


def export(dataset: dict[str, dict], out_dir: Path, seed: int) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for profile_id, data in dataset.items():
        outputs = {
            f"profile_{profile_id}.csv": lambda p, d=data: _write_csv(p, d["transactions"]),
            f"profile_{profile_id}.json": lambda p, d=data: _write_text(p, json_text(d["transactions"])),
            f"profile_{profile_id}_config.json": lambda p, d=data: _write_text(p, json_text(d["config"])),
            f"demo_events_{profile_id}.csv": lambda p, d=data: _write_csv(p, d["demo_events"]),
            f"demo_events_{profile_id}.json": lambda p, d=data: _write_text(p, json_text(d["demo_events"])),
        }
        for name, writer in outputs.items():
            writer(out_dir / name)
            written.append(name)
    documents = [doc for data in dataset.values() for doc in data["documents"]]
    _write_text(out_dir / "document_candidates.json", json_text(documents))
    written.append("document_candidates.json")

    manifest = {
        "generator": "simulation/generate_profiles.py",
        "generator_version": GENERATOR_VERSION,
        "contract_version": "2.0",
        "seed": seed,
        "history_period": {"start": PERIOD_START.isoformat(), "end_exclusive": PERIOD_END.isoformat()},
        "demo_month": month_key(*DEMO_MONTH),
        "profiles": {
            pid: {
                "transactions": len(d["transactions"]),
                "demo_events": len(d["demo_events"]),
                "document_candidates": len(d["documents"]),
                "first_transaction_id": d["transactions"][0]["transaction_id"],
                "last_transaction_id": d["transactions"][-1]["transaction_id"],
            }
            for pid, d in dataset.items()
        },
        "files_sha256": {name: hashlib.sha256((out_dir / name).read_bytes()).hexdigest()
                         for name in sorted(written)},
    }
    _write_text(out_dir / "profiles_manifest.json", json_text(manifest))
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, default=DATASET_DIR)
    args = parser.parse_args()

    dataset = generate_profiles(args.seed)
    validate_dataset(dataset)
    manifest = export(dataset, args.out, args.seed)
    for pid, info in manifest["profiles"].items():
        print(f"Profile {pid}: {info['transactions']} transactions, {info['demo_events']} demo events, "
              f"{info['document_candidates']} bills")
    print(f"Contract validation OK; files written to {args.out}")


if __name__ == "__main__":
    main()
