import csv
import json
from pathlib import Path

import pytest

from penny.finance.budgets.budgets import propose_budget, budget_status

DATA = (
    Path(__file__).resolve().parents[1]
    / "simulation" / "datasets" / "profiles"
)


def test_propose_budget():
    result = propose_budget(
        200000,
        {"groceries": 30000, "transport": 20000, "leisure": 10000},
        {"housing": 80000},
    )

    assert result["allocations"] == {
        "housing": 80000,
        "groceries": 60000,
        "transport": 40000,
        "leisure": 20000,
    }

    assert result["unallocated_cents"] == 0
    assert result["feasible"]


def test_rounding():
    result = propose_budget(100, {"a": 1, "b": 1, "c": 1}, {})

    assert result["allocations"] == {"a": 34, "b": 33, "c": 33}
    assert result["allocated_cents"] == 100


def test_insufficient_income():
    result = propose_budget(50000, {}, {"housing": 60000})

    assert not result["feasible"]
    assert result["shortfall_cents"] == 10000


def test_no_history():
    result = propose_budget(100000, {}, {"housing": 40000})

    assert result["unallocated_cents"] == 60000


def test_no_budgets():
    assert budget_status([], [], "2026-12") == []


@pytest.mark.parametrize("spent,level,reached", [
    (-100, "ok", []),
    (0, "ok", []),
    (1, "critical", [100]),
])
def test_zero_budget(spent, level, reached):
    budget = {"profile_id": "A", "month": "2026-12",
              "category": "groceries", "limit_cents": 0}
    transactions = [] if spent == 0 else [{
        "posted_at": "2026-12-05", "category": "groceries",
        "kind": "expense" if spent > 0 else "refund", "amount_cents": -spent,
    }]
    result = budget_status([budget], transactions, "2026-12")[0]
    assert (result["level"], result["thresholds_reached"]) == (level, reached)
    assert result["used_pct"] is None


@pytest.mark.parametrize(
    "spent,level",
    [
        (7999, "ok"),
        (8000, "warning"),
        (9999, "warning"),
        (10000, "critical"),
        (12000, "critical"),
    ],
)
def test_thresholds(spent, level):
    budgets = [{
        "profile_id": "A",
        "month": "2026-12",
        "category": "groceries",
        "limit_cents": 10000,
    }]

    transactions = [{
        "posted_at": "2026-12-05",
        "kind": "expense",
        "category": "groceries",
        "amount_cents": -spent,
    }]

    result = budget_status(budgets, transactions, "2026-12")[0]

    assert result["level"] == level
    assert result["remaining_cents"] == 10000 - spent


@pytest.mark.parametrize("profile", ["A", "B"])
def test_profile_budgets(profile):
    config = json.loads(
        (DATA / f"profile_{profile}_config.json")
        .read_text(encoding="utf-8")
    )

    expected = json.loads(
        (DATA.parent / "references" / "expected_results.json")
        .read_text(encoding="utf-8")
    )["profiles"][profile]["budget_status"]

    with (DATA / f"profile_{profile}.csv").open(
        encoding="utf-8", newline=""
    ) as file:
        transactions = list(csv.DictReader(file))

    for row in transactions:
        row["amount_cents"] = int(row["amount_cents"])

    for month, expected_status in expected.items():
        results = budget_status(
            config["budgets"],
            transactions,
            month,
            warning_pct=config["settings"]["warning_threshold_pct"],
            critical_pct=config["settings"]["critical_threshold_pct"],
        )

        actual = {
            row["category"]: {
                k: v for k, v in row.items()
                if k not in ("profile_id", "month", "category")
            }
            for row in results
        }

        assert actual == expected_status
