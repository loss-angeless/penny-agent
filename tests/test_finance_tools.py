import asyncio
from datetime import date

from penny.agent.finance_tools import finance_tools
from tests.test_finance_repository import db


def make_tools(db, profile="A", stale=None):
    tools = finance_tools(
        db,
        session=None,
        account_id=profile,
        clock={"date": date(2026, 11, 30)},
        stale=stale,
    )

    return {tool.name: tool for tool in tools}


def invoke(tools, name, **args):
    return asyncio.run(tools[name].ainvoke(args))


def test_registered_tools(db):
    assert set(make_tools(db)) == {
        "get_expense_report",
        "get_budget_status",
        "get_savings_progress",
        "get_financial_summary",
    }


def test_expense_report(db):
    result = invoke(
        make_tools(db),
        "get_expense_report",
        start_date="2026-11-01",
        end_date="2026-11-30",
    )

    assert result["spent_cents"] == 131054
    assert result["spent_display"] == "1310.54 EUR"


def test_category_report(db):
    result = invoke(
        make_tools(db),
        "get_expense_report",
        start_date="2026-11-01",
        end_date="2026-11-30",
        category="groceries",
    )

    assert result["spent_cents"] == 23776


def test_budget_status(db):
    result = invoke(
        make_tools(db),
        "get_budget_status",
        month="2026-11",
        category="transport",
    )

    rows = result["budget_status"]

    assert len(rows) == 1
    assert rows[0]["category"] == "transport"
    assert rows[0]["limit_cents"] == 12000
    assert rows[0]["limit_display"] == "120.00 EUR"


def test_savings_progress(db):
    result = invoke(
        make_tools(db),
        "get_savings_progress",
    )

    assert result["savings_status"]

    for goal in result["savings_status"]:
        assert "progress_cents" in goal
        assert "progress_display" in goal


def test_financial_summary(db):
    result = invoke(
        make_tools(db),
        "get_financial_summary",
    )

    assert result["report"]["spent_cents"] == 131054
    assert "budget_status" in result
    assert "savings_status" in result


def test_stale_warning(db):
    result = invoke(
        make_tools(db, stale="Bank data unavailable"),
        "get_financial_summary",
    )

    assert result["data_warning"] == "Bank data unavailable"


def test_read_only(db):
    before = db.connection.total_changes

    invoke(make_tools(db), "get_financial_summary")

    assert db.connection.total_changes == before


def test_future_period(db):
    result = invoke(
        make_tools(db),
        "get_expense_report",
        start_date="2026-12-01",
        end_date="2026-12-31",
    )

    assert result["transaction_count"] == 0
    assert result["spent_cents"] == 0