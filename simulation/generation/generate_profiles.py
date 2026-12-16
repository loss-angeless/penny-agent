"""Reproducible generator for Penny's two synthetic profiles (data contract v2.0 proposal).

Run from the project root:

    python -m simulation.generation.generate_profiles --seed 20261201

Profile A: public employee, fixed salary and predictable spending.
Profile B: variable-income worker, low-cash months and budgets that are exceeded.

Each profile has two parts, generated with separate random streams:
- the 12-month bank history before the simulation (2025-12-01 to 2026-12-01, excluded),
  exported as `profile_<X>.csv/json` and loaded into the mock bank at startup;
- the 90-day timeline (2026-12-01 to 2027-03-01, excluded), exported as
  `timeline_<X>.csv/json`: bank transactions, including cash withdrawals, that the
  scenario adds to the bank on their own day. It is NOT part of the initial history.

User-uploaded cash expenses are separate files in `datasets/cash/`; `cash_uploads.json`
says which file each profile uploads on which simulated day (some uploads are repeated
or contain invalid rows on purpose). CSV, JSON and mock bank data come from one
canonical list per profile, so they contain the same transactions.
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

from penny.storage.contracts import validate_budget, validate_transaction

GENERATOR_VERSION = "2.0"
DEFAULT_SEED = 20261201
DATASET_DIR = Path(__file__).resolve().parents[1] / "datasets"
CASH_DIR = DATASET_DIR / "cash"
PERIOD_START = date(2025, 12, 1)          # included
PERIOD_END = date(2026, 12, 1)            # excluded
SIM_START = PERIOD_END                    # day 1 of the simulation
SIM_DAYS = 90
SIM_END = SIM_START + timedelta(days=SIM_DAYS)   # 2027-03-01, excluded: day 90 is 2027-02-28
TIMELINE_ID_START = 9001                  # ID block reserved for timeline transactions

CSV_FIELDS = [
    "transaction_id", "account_id", "posted_at", "amount_cents", "currency",
    "description", "merchant", "category", "kind", "source", "external_id",
]
BUDGET_CODES = {"groceries": "ALIM", "transport": "TRAS", "leisure": "TEMP", "shopping": "ACQU"}


# --------------------------------------------------------------------------- helpers

def months_between(start: date, end: date) -> list[tuple[int, int]]:
    months, y, m = [], start.year, start.month
    while date(y, m, 1) < end:
        months.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


def history_months() -> list[tuple[int, int]]:
    return months_between(PERIOD_START, PERIOD_END)


def timeline_months() -> list[tuple[int, int]]:
    return months_between(SIM_START, SIM_END)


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

    def __init__(self, profile_id: str, start: date = PERIOD_START, end: date = PERIOD_END,
                 first_number: int = 1) -> None:
        self.profile_id = profile_id
        self.start, self.end, self.first_number = start, end, first_number
        self.rows: list[dict[str, Any]] = []

    def _add(self, day: date, amount: int, description: str, merchant: str | None,
             category: str | None, kind: str, document: dict | None = None) -> None:
        if not self.start <= day < self.end:
            raise ValueError(f"date outside the ledger period: {day}")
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

    def withdrawal(self, day: date, value: int, description: str = "Cash withdrawal") -> None:
        """ATM withdrawal: reduces the bank balance, has no category and is not spending."""
        self._add(day, -value, description, None, None, "withdrawal")

    def finalize(self) -> tuple[list[dict], list[dict]]:
        """Sort by date (insertion order on ties) and assign IDs."""
        transactions, documents = [], []
        ordered = sorted(self.rows, key=lambda r: (r["posted_at"], r["_seq"]))
        for number, row in enumerate(ordered, start=self.first_number):
            tx = canonical_row(self.profile_id, number, row)
            transactions.append(tx)
            if row["_document"]:
                documents.append({**row["_document"], "transaction_id": tx["transaction_id"],
                                  "profile_id": self.profile_id, "amount_cents": -row["amount_cents"],
                                  "due_date": tx["posted_at"], "vendor": row["merchant"],
                                  "category": row["category"]})
        return transactions, documents


def canonical_row(profile_id: str, number: int, row: dict) -> dict:
    """The one shared row format: CSV, JSON and the mock bank are all written from it."""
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
    for y, m in history_months() + timeline_months():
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
    return {'budget': {'enabled': 1, 'warning_pct': 80, 'critical_pct': 100}}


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


def a_month(ledger: Ledger, rng: random.Random, y: int, m: int) -> None:
    """One ordinary month of profile A (same random draws in history and timeline)."""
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


A_BUDGET = {"groceries": 36000, "transport": 12000, "leisure": 20000, "shopping": 15000}


def profile_a(rng: random.Random) -> tuple[dict, list[dict], list[dict]]:
    ledger = Ledger("A")
    for y, m in history_months():
        a_month(ledger, rng, y, m)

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
        # Planned history budget: raised in advance for August (holiday) and December 2025 (gifts).
        # During the simulation the approved budget recurs unchanged (see timeline_budgets_are_constant).
        "budgets": budgets_for("A", A_BUDGET,
                               {("2026-08", "leisure"): 65000, ("2025-12", "shopping"): 25000}),
    }
    config['proactive'] = proactive_defaults()
    config['autonomy'] = {'enabled': 1, 'wakes_per_day': 3, 'report_days': 7, 'response_preference': ''}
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


def b_month(ledger: Ledger, rng: random.Random, y: int, m: int, planned_income: int, lean: bool,
            first_invoice: int) -> int:
    """One ordinary month of profile B; returns the last invoice number used."""
    label = month_label(y, m)
    invoice = first_invoice
    total = round(planned_income * rng.uniform(0.92, 1.08) / 100) * 100
    # Under 1,000 EUR the month is paid by one client, otherwise split into 2 or 3 invoices.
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
    # In a lean month B cuts leisure and skips extra shopping.
    random_events(ledger, rng, y, m, LEISURE, rng.randint(1, 2) if lean else rng.randint(2, 5), "leisure")
    pharmacy(ledger, rng, y, m, 0.3)
    if not lean and rng.random() < 0.4:
        random_events(ledger, rng, y, m, PURCHASES, 1, "shopping")
    if m in (12, 3, 6, 9):
        ledger.expense(date(y, m, 10), 9000, "Accountant (quarterly)", "Accounting Firm Demo", "other")
    return invoice


B_BUDGET = {"groceries": 26000, "transport": 20000, "leisure": 15000, "shopping": 10000}


def profile_b(rng: random.Random) -> tuple[dict, list[dict], list[dict]]:
    ledger = Ledger("B")
    invoice = 0
    for y, m in history_months():
        invoice = b_month(ledger, rng, y, m, B_INCOME_PLAN[(y, m)], (y, m) in B_LEAN_MONTHS, invoice)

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
        "budgets": budgets_for("B", B_BUDGET, {}),
    }
    config['proactive'] = proactive_defaults()
    config['autonomy'] = {'enabled': 1, 'wakes_per_day': 3, 'report_days': 7, 'response_preference': ''}
    return config, transactions, documents


# --------------------------------------------------------------------------- 90-day timeline

# B's invoicing during the simulation: a good December, a lean January, a recovery in February.
B_TIMELINE_INCOME = {(2026, 12): 200000, (2027, 1): 70000, (2027, 2): 170000}
B_TIMELINE_LEAN = {(2027, 1)}


def timeline_a(rng: random.Random) -> tuple[list[dict], list[dict]]:
    """A's 90 days: same habits as the history, plus Christmas and winter-sales pressure."""
    ledger = Ledger("A", SIM_START, SIM_END, TIMELINE_ID_START)
    for y, m in timeline_months():
        a_month(ledger, rng, y, m)
    ledger.income(date(2026, 12, 15), 180000, "13th-month salary 2026", "Public employer", "salary")
    # EUR 200 withdrawal; the EUR 30 cash grocery expense is in cash_A_01.csv (overview example).
    ledger.withdrawal(date(2026, 12, 14), 20000)
    ledger.expense(date(2026, 12, 19), 18000, "Christmas gifts", "Various shops", "shopping")
    ledger.expense(date(2026, 12, 23), 8500, "Christmas dinner shopping", "Esselunga", "groceries")
    ledger.expense(date(2027, 1, 9), 6000, "Winter sales jacket", "Clothing Demo", "shopping")
    # Two identical, legitimate expenses on the same day: they must NOT be deduplicated.
    ledger.expense(date(2027, 1, 10), 120, "Coffee", "Central Bar", "leisure")
    ledger.expense(date(2027, 1, 10), 120, "Coffee", "Central Bar", "leisure")
    ledger.refund(date(2027, 1, 16), 6000, "Winter sales jacket return", "Clothing Demo", "shopping")
    ledger.expense(date(2027, 2, 14), 7500, "Valentine's dinner", "Trattoria Demo", "leisure")
    ledger.withdrawal(date(2027, 2, 20), 10000)
    return ledger.finalize()


def timeline_b(rng: random.Random, first_invoice: int) -> tuple[list[dict], list[dict]]:
    """B's 90 days: tyre change in December, a lean January with low cash, car insurance in February."""
    ledger = Ledger("B", SIM_START, SIM_END, TIMELINE_ID_START)
    invoice = first_invoice
    for y, m in timeline_months():
        invoice = b_month(ledger, rng, y, m, B_TIMELINE_INCOME[(y, m)], (y, m) in B_TIMELINE_LEAN, invoice)
    ledger.expense(date(2026, 12, 5), 10500, "Winter tyre change", "Garage Demo", "transport")
    ledger.withdrawal(date(2026, 12, 9), 15000)
    ledger.expense(date(2026, 12, 18), 9000, "Christmas gifts", "Various shops", "shopping")
    # EUR 200 withdrawal; the EUR 30 cash grocery expense of the same day is in cash_B_02.json.
    ledger.withdrawal(date(2027, 1, 8), 20000)
    ledger.expense(date(2027, 1, 9), 3500, "Online order", "Online Shop Demo", "shopping")
    ledger.expense(date(2027, 1, 14), 14000, "Laptop repair (work)", "Electronics Demo", "other")
    ledger.refund(date(2027, 1, 20), 3500, "Online order return", "Online Shop Demo", "shopping")
    ledger.withdrawal(date(2027, 2, 6), 10000)
    ledger.expense(date(2027, 2, 10), 52000, "Annual car insurance", "Insurance Demo", "transport")
    return ledger.finalize()


def count_invoices(transactions: list[dict]) -> int:
    return sum(1 for tx in transactions if tx["description"].startswith("Invoice payment no."))


# --------------------------------------------------------------------------- cash expenses uploaded by the user

# (transaction_id, posted_at, amount_cents, description, merchant, category[, kind])
# Amounts are positive here; expenses are written as negative cents. A row with kind "income"
# makes the importer reject the whole file (cash files may contain expenses only).
CASH_FILES = {
    "cash_A_01.csv": [("A_CASH_0001", "2026-12-15", 3000, "Cash groceries", "Local market", "groceries")],
    "cash_A_02.json": [("A_CASH_0002", "2026-12-31", 1800, "New Year's Eve snacks", None, "groceries"),
                       ("A_CASH_0003", "2027-01-01", 500, "Coffee and pastry", "Central Bar", "leisure")],
    # Row 1 reuses A_CASH_0003 with a different amount: an ID conflict, not a duplicate.
    "cash_A_03.csv": [("A_CASH_0003", "2027-01-01", 900, "Coffee and pastry", "Central Bar", "leisure"),
                      ("A_CASH_0004", "2027-01-26", 1200, "Barber", None, "other")],
    "cash_A_04.json": [("A_CASH_0005", "2027-02-21", 4000, "Farmers market", None, "groceries"),
                       ("A_CASH_0006", "2027-02-21", 650, "Taxi", None, "transport")],
    "cash_B_01.csv": [("B_CASH_0001", "2026-12-09", 2500, "Market groceries", "Local market", "groceries"),
                      ("B_CASH_0002", "2026-12-10", 400, "Parking meter", None, "transport")],
    # Rows 2 and 3 are invalid (unknown category, zero amount); rows 1 and 4 must still be imported.
    "cash_B_02.json": [("B_CASH_0003", "2027-01-08", 3000, "Cash groceries", "Local market", "groceries"),
                       ("B_CASH_0004", "2027-01-08", 2000, "Card game night", None, "gambling"),
                       ("B_CASH_0005", "2027-01-09", 0, "Empty receipt", None, "other"),
                       ("B_CASH_0006", "2027-01-09", 1500, "Street food", None, "leisure")],
    "cash_B_03.csv": [("B_CASH_0007", "2027-01-15", 5000, "Cash payment from a client", None, "other_income",
                       "income")],
    "cash_B_04.csv": [("B_CASH_0008", "2027-02-07", 2200, "Market groceries", "Local market", "groceries"),
                      ("B_CASH_0009", "2027-02-08", 800, "Cinema ticket", None, "leisure")],
}
# Simulated day (1-90) on which each file is uploaded; a file listed twice is a repeated upload.
CASH_UPLOADS = {
    "A": [(16, "cash_A_01.csv"), (33, "cash_A_02.json"), (34, "cash_A_02.json"), (58, "cash_A_03.csv"),
          (83, "cash_A_04.json")],
    "B": [(10, "cash_B_01.csv"), (11, "cash_B_01.csv"), (40, "cash_B_02.json"), (47, "cash_B_03.csv"),
          (70, "cash_B_04.csv")],
}


def cash_rows(name: str) -> list[dict]:
    rows = []
    for spec in CASH_FILES[name]:
        transaction_id, posted_at, value, description, merchant, category = spec[:6]
        kind = spec[6] if len(spec) > 6 else "expense"
        profile_id = transaction_id.split("_")[0]
        rows.append({
            "transaction_id": transaction_id, "account_id": profile_id, "posted_at": posted_at,
            "amount_cents": value if kind == "income" else -value, "currency": "EUR",
            "description": description, "merchant": merchant, "category": category, "kind": kind,
            "source": "csv" if name.endswith(".csv") else "json", "external_id": transaction_id,
        })
    return rows


def cash_uploads() -> list[dict]:
    """Upload schedule: which cash file each profile sends on which simulated day."""
    return [{"profile_id": pid, "day": day, "date": (SIM_START + timedelta(days=day - 1)).isoformat(),
             "file": f"simulation/datasets/cash/{name}"}
            for pid in sorted(CASH_UPLOADS) for day, name in CASH_UPLOADS[pid]]


# --------------------------------------------------------------------------- generation and export

def generate_profiles(seed: int = DEFAULT_SEED) -> dict[str, dict]:
    """Return config, history, 90-day timeline and document candidates for each profile."""
    result = {}
    for offset, (profile_id, builder) in enumerate((("A", profile_a), ("B", profile_b))):
        rng = random.Random(seed * 10 + offset)
        config, transactions, documents = builder(rng)
        # A separate stream: changing the timeline never changes the history.
        timeline_rng = random.Random(seed * 10 + 100 + offset)
        if profile_id == "A":
            timeline, timeline_documents = timeline_a(timeline_rng)
        else:
            timeline, timeline_documents = timeline_b(timeline_rng, count_invoices(transactions))
        config["simulation"] = {"start_date": SIM_START.isoformat(), "duration_days": SIM_DAYS,
                                "last_date": (SIM_END - timedelta(days=1)).isoformat()}
        result[profile_id] = {"config": config, "transactions": transactions, "timeline": timeline,
                              "documents": documents + timeline_documents}
    return result


def timeline_budgets_are_constant(config: dict) -> None:
    """The approved budget recurs during the run, so the generated monthly limits must not change."""
    months = {month_key(y, m) for y, m in timeline_months()}
    limits: dict[str, set[int]] = {}
    for budget in config["budgets"]:
        if budget["month"] in months:
            limits.setdefault(budget["category"], set()).add(budget["limit_cents"])
    if any(len(values) != 1 for values in limits.values()):
        raise ValueError("Timeline budgets must be the same in every simulated month")


def validate_dataset(dataset: dict[str, dict]) -> None:
    """Validate every row with core/contracts.py (raises ValueError on the first error)."""
    for profile_id, data in dataset.items():
        for row in data["transactions"] + data["timeline"]:
            validate_transaction(row)
        if any(not PERIOD_START.isoformat() <= row["posted_at"] < PERIOD_END.isoformat()
               for row in data["transactions"]):
            raise ValueError("History row outside the history period")
        if any(not SIM_START.isoformat() <= row["posted_at"] < SIM_END.isoformat() for row in data["timeline"]):
            raise ValueError("Timeline row outside the simulation period")
        for budget in data["config"]["budgets"]:
            validate_budget(budget)
        timeline_budgets_are_constant(data["config"])
    for name in CASH_FILES:
        for row in cash_rows(name):
            if not SIM_START.isoformat() <= row["posted_at"] < SIM_END.isoformat():
                raise ValueError(f"Cash row outside the simulation period: {row['transaction_id']}")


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
    [(out_dir / name).mkdir(exist_ok=True) for name in ("profiles", "cash", "documents", "references")]
    written = []
    for profile_id, data in dataset.items():
        outputs = {
            f"profile_{profile_id}.csv": lambda p, d=data: _write_csv(p, d["transactions"]),
            f"profile_{profile_id}.json": lambda p, d=data: _write_text(p, json_text(d["transactions"])),
            f"profile_{profile_id}_config.json": lambda p, d=data: _write_text(p, json_text(d["config"])),
            f"timeline_{profile_id}.csv": lambda p, d=data: _write_csv(p, d["timeline"]),
            f"timeline_{profile_id}.json": lambda p, d=data: _write_text(p, json_text(d["timeline"])),
        }
        for name, writer in outputs.items():
            writer(out_dir / "profiles" / name)
            written.append(f"profiles/{name}")
    for name in CASH_FILES:
        path = out_dir / "cash" / name
        if name.endswith(".csv"):
            _write_csv(path, cash_rows(name))
        else:
            _write_text(path, json_text(cash_rows(name)))
        written.append(f"cash/{name}")
    _write_text(out_dir / "cash" / "cash_uploads.json", json_text(cash_uploads()))
    written.append("cash/cash_uploads.json")
    documents = [doc for data in dataset.values() for doc in data["documents"]]
    _write_text(out_dir / "documents" / "document_candidates.json", json_text(documents))
    written.append("documents/document_candidates.json")

    manifest = {
        "generator": "simulation/generation/generate_profiles.py",
        "generator_version": GENERATOR_VERSION,
        "contract_version": "2.0",
        "seed": seed,
        "history_period": {"start": PERIOD_START.isoformat(), "end_exclusive": PERIOD_END.isoformat()},
        "simulation_period": {"start": SIM_START.isoformat(), "end_exclusive": SIM_END.isoformat(),
                              "days": SIM_DAYS},
        "profiles": {
            pid: {
                "transactions": len(d["transactions"]),
                "timeline_transactions": len(d["timeline"]),
                "timeline_withdrawals": sum(1 for t in d["timeline"] if t["kind"] == "withdrawal"),
                "document_candidates": len(d["documents"]),
                "cash_uploads": len(CASH_UPLOADS[pid]),
                "first_transaction_id": d["transactions"][0]["transaction_id"],
                "last_transaction_id": d["transactions"][-1]["transaction_id"],
            }
            for pid, d in dataset.items()
        },
        "files_sha256": {name: hashlib.sha256((out_dir / name).read_bytes()).hexdigest()
                         for name in sorted(written)},
    }
    _write_text(out_dir / "profiles" / "profiles_manifest.json", json_text(manifest))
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
        print(f"Profile {pid}: {info['transactions']} history transactions, "
              f"{info['timeline_transactions']} timeline transactions "
              f"({info['timeline_withdrawals']} withdrawals), {info['cash_uploads']} cash uploads, "
              f"{info['document_candidates']} bills")
    print(f"Contract validation OK; files written to {args.out}")


if __name__ == "__main__":
    main()
