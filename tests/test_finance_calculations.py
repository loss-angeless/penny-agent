import csv
import json
from pathlib import Path

import pytest

from penny.finance.calculations import (
    compute_expense_report,
    group_expenses_by_category,
    compare_periods,
)

SIM = Path(__file__).resolve().parents[1] / "simulation"

EDGE = json.loads(
    (SIM / "edge_cases.json").read_text(encoding="utf-8")
)

CASES = [
    c for c in EDGE["cases"]
    if c["function"] == "summarize"
]


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_expense_report(case):
    data = case["input"]
    rows = [
        {**EDGE["row_defaults"], **row}
        for row in data["transactions"]
    ]

    result = compute_expense_report(
        rows, data["start"], data["end"]
    )

    for key, expected in case["expected"].items():
        assert result[key] == expected

    assert group_expenses_by_category(
        rows, data["start"], data["end"]
    ) == case["expected"]["spent_by_category"]


@pytest.mark.parametrize("profile", ["A", "B"])
def test_profile_totals(profile):
    datasets = SIM / "datasets"

    with (datasets / f"profile_{profile}.csv").open(
        encoding="utf-8", newline=""
    ) as file:
        rows = list(csv.DictReader(file))

    for row in rows:
        row["amount_cents"] = int(row["amount_cents"])

    expected = json.loads(
        (datasets / "expected_results.json")
        .read_text(encoding="utf-8")
    )["profiles"][profile]["totals"]

    assert compute_expense_report(
        rows, expected["start"], expected["end"]
    ) == expected


def test_missing_category():
    rows = [
        {"posted_at": "2026-11-05", "amount_cents": -500,
         "kind": "expense"},
        {"posted_at": "2026-11-05", "amount_cents": 1000,
         "kind": "income", "category": None},
    ]

    result = compute_expense_report(
        rows, "2026-11-01", "2026-12-01"
    )

    assert result["spent_by_category"] == {"other": 500}
    assert result["income_by_category"] == {"other_income": 1000}


def test_compare_periods():
    rows = [
        {"posted_at": "2026-10-10", "amount_cents": -1000,
         "kind": "expense", "category": "groceries"},
        {"posted_at": "2026-11-10", "amount_cents": -1500,
         "kind": "expense", "category": "groceries"},
        {"posted_at": "2026-11-15", "amount_cents": -500,
         "kind": "expense", "category": "transport"},
    ]

    result = compare_periods(
        iter(rows),
        ("2026-10-01", "2026-11-01"),
        ("2026-11-01", "2026-12-01"),
    )

    assert result["income_delta_cents"] == 0
    assert result["spent_delta_cents"] == 1000
    assert result["net_delta_cents"] == -1000
    assert result["category_deltas"] == {
        "groceries": 500,
        "transport": 500,
    }