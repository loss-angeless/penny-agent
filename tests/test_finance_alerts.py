import json
from pathlib import Path

import pytest

from penny.finance.budgets.alerts import evaluate_thresholds

EDGE = json.loads(
    (Path(__file__).resolve().parents[1]
     / "simulation" / "evaluation" / "edge_cases.json")
    .read_text(encoding="utf-8")
)

ROW = {
    "profile_id": "A",
    "month": "2026-11",
    "category": "groceries",
    "limit_cents": 10000,
    "spent_cents": 0,
}


@pytest.mark.parametrize(
    "spent,expected",
    [
        (0, []),
        (7999, []),
        (8000, ["warning"]),
        (9999, ["warning"]),
        (10000, ["warning", "critical"]),
        (12000, ["warning", "critical"]),
    ],
)
def test_thresholds(spent, expected):
    events = evaluate_thresholds([
        {**ROW, "spent_cents": spent}
    ])

    assert [e["facts"]["level"] for e in events] == expected


def test_reference_deduplication():
    case = next(
        c for c in EDGE["cases"]
        if c["id"] == "EC12_alerts_not_repeated"
    )

    actual = []

    for step in case["input"]["steps"]:
        spent = max(
            (int(key.rsplit(":", 1)[1]) * 100
             for key in step["reached"]),
            default=0,
        )

        events = evaluate_thresholds(
            [{**ROW, "spent_cents": spent}],
            previous_alerts=step["previous"],
        )

        actual.append([e["event_id"] for e in events])

    assert actual == case["expected"]["new"]


def test_custom_thresholds():
    events = evaluate_thresholds(
        [{**ROW, "spent_cents": 6000}],
        {
            "warning_threshold_pct": 60,
            "critical_threshold_pct": 90,
        },
    )

    assert len(events) == 1
    assert events[0]["event_id"] == "A:2026-11:groceries:60"


@pytest.mark.parametrize(
    "field,value",
    [
        ("profile_id", "B"),
        ("month", "2026-12"),
        ("category", "transport"),
    ],
)
def test_deduplication_scope(field, value):
    events = evaluate_thresholds(
        [{**ROW, field: value, "spent_cents": 8000}],
        previous_alerts=["A:2026-11:groceries:80"],
    )

    assert len(events) == 1


def test_duplicate_rows():
    row = {**ROW, "spent_cents": 8000}

    assert len(evaluate_thresholds([row, row])) == 1


def test_no_budgets():
    assert evaluate_thresholds([]) == []


@pytest.mark.parametrize("spent,levels", [
    (-100, []),
    (0, []),
    (1, ["critical"]),
])
def test_zero_budget_alerts(spent, levels):
    events = evaluate_thresholds([{**ROW, "limit_cents": 0, "spent_cents": spent}])
    assert [event["facts"]["level"] for event in events] == levels


def test_invalid_thresholds():
    with pytest.raises(ValueError):
        evaluate_thresholds([], {
            "warning_threshold_pct": 100,
            "critical_threshold_pct": 80,
        })


def test_json_serializable():
    events = evaluate_thresholds([
        {**ROW, "spent_cents": 10000}
    ])

    assert json.loads(json.dumps(events)) == events
