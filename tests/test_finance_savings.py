import json
from pathlib import Path

import pytest

from penny.finance.savings import savings_progress

SIM = Path(__file__).resolve().parents[1] / "simulation"
DATA = SIM / "datasets"

EDGE = json.loads(
    (SIM / "edge_cases.json").read_text(encoding="utf-8")
)

CASES = [
    c for c in EDGE["cases"]
    if c["function"] == "savings_progress"
]

GOAL = {
    "goal_id": "G1",
    "name": "Emergency fund",
    "target_cents": 100000,
    "deadline": "2026-12-31",
}


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_savings_edge_cases(case):
    data = case["input"]

    result = savings_progress(
        data["goal"], data["contributions"], data["as_of"]
    )

    for key, expected in case["expected"].items():
        assert result[key] == expected


@pytest.mark.parametrize("profile", ["A", "B"])
def test_profile_savings(profile):
    config = json.loads(
        (DATA / f"profile_{profile}_config.json")
        .read_text(encoding="utf-8")
    )

    expected = json.loads(
        (DATA / "expected_results.json")
        .read_text(encoding="utf-8")
    )["profiles"][profile]["savings"]

    for goal in config["savings_goals"]:
        target = expected[goal["goal_id"]]

        result = savings_progress(
            goal,
            config["savings_contributions"],
            target["as_of_date"],
        )

        for key, value in target.items():
            assert result[key] == value


def test_required_pace():
    result = savings_progress(GOAL, [], "2026-12-01")

    assert result["days_remaining"] == 30
    assert result["required_daily_cents"] == 3334
    assert result["status"] == "in_progress"


@pytest.mark.parametrize("as_of", ["2026-12-31", "2027-01-01"])
def test_deadline_reached(as_of):
    result = savings_progress(GOAL, [], as_of)

    assert result["days_remaining"] == 0
    assert result["required_daily_cents"] is None
    assert result["status"] == "deadline_reached"


def test_completed_goal():
    contributions = [{
        "goal_id": "G1",
        "date": "2026-12-01",
        "amount_cents": 120000,
    }]

    result = savings_progress(GOAL, contributions, "2026-12-01")

    assert result["progress_pct"] == 120.0
    assert result["remaining_cents"] == 0
    assert result["required_daily_cents"] == 0
    assert result["status"] == "completed"


@pytest.mark.parametrize("target", [0, -100])
def test_invalid_target(target):
    with pytest.raises(ValueError):
        savings_progress(
            {**GOAL, "target_cents": target},
            [],
            "2026-12-01",
        )