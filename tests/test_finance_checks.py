import json

from penny.finance.checks import run_financial_check
from penny.finance.calculations import compute_expense_report

TRANSACTIONS = [
    {
        "posted_at": "2026-12-01",
        "kind": "income",
        "category": "salary",
        "amount_cents": 200000,
    },
    {
        "posted_at": "2026-12-05",
        "kind": "expense",
        "category": "groceries",
        "amount_cents": -8500,
    },
]

BUDGETS = [{
    "profile_id": "A",
    "month": "2026-12",
    "category": "groceries",
    "limit_cents": 10000,
}]

GOALS = [{
    "goal_id": "G1",
    "name": "Emergency fund",
    "target_cents": 100000,
    "deadline": "2026-12-31",
}]

CONTRIBUTIONS = [{
    "goal_id": "G1",
    "date": "2026-12-01",
    "amount_cents": 20000,
}]


def run_check(**overrides):
    args = {
        "transactions": TRANSACTIONS,
        "budgets": BUDGETS,
        "savings_goals": GOALS,
        "savings_contributions": CONTRIBUTIONS,
        "as_of_date": "2026-12-05",
    }

    return run_financial_check(**{**args, **overrides})


def test_complete_check():
    result = run_check()

    assert result["report"]["income_cents"] == 200000
    assert result["report"]["spent_cents"] == 8500
    assert result["report"]["net_cents"] == 191500

    assert result["budget_status"][0]["remaining_cents"] == 1500
    assert result["budget_status"][0]["level"] == "warning"

    assert len(result["budget_alerts"]) == 1
    assert result["savings_status"][0]["progress_pct"] == 20.0


def test_report_consistency():
    result = run_check()

    assert result["report"] == compute_expense_report(
        TRANSACTIONS, "2026-12-01", "2026-12-06"
    )


def test_empty_data():
    result = run_check(
        transactions=[],
        budgets=[],
        savings_goals=[],
        savings_contributions=[],
    )

    assert result["report"]["spent_cents"] == 0
    assert result["budget_status"] == []
    assert result["budget_alerts"] == []
    assert result["savings_status"] == []


def test_future_transactions():
    future = {
        **TRANSACTIONS[1],
        "posted_at": "2026-12-06",
    }

    result = run_check(
        transactions=[*TRANSACTIONS, future]
    )

    assert result["report"]["spent_cents"] == 8500
    assert result["budget_status"][0]["spent_cents"] == 8500


def test_previous_alerts():
    first = run_check()

    previous = [
        event["event_id"]
        for event in first["budget_alerts"]
    ]

    second = run_check(previous_alerts=previous)

    assert second["budget_alerts"] == []


def test_custom_thresholds():
    result = run_check(settings={
        "warning_threshold_pct": 90,
        "critical_threshold_pct": 100,
    })

    assert result["budget_status"][0]["level"] == "ok"
    assert result["budget_alerts"] == []


def test_json_serializable():
    result = run_check()

    assert json.loads(json.dumps(result)) == result