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
        "get_budget_proposal",
        "get_period_comparison",
        "get_monthly_income",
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

def test_budget_proposal(db):
    result = invoke(
        make_tools(db),
        "get_budget_proposal",
        income_cents=200000,
        history_start="2026-11-01",
        history_end="2026-11-30",
        fixed_expenses={"housing": 80000},
    )

    assert result["feasible"]
    assert result["allocated_cents"] == 200000
    assert result["allocations"]["housing"] == 80000
    assert result["allocations_display"]["housing"] == "800.00 EUR"
    assert result["requires_approval"] is True


def test_proposal_read_only(db):
    before = db.connection.total_changes

    invoke(
        make_tools(db),
        "get_budget_proposal",
        income_cents=200000,
        history_start="2026-11-01",
        history_end="2026-11-30",
        fixed_expenses={},
    )

    assert db.connection.total_changes == before


def test_period_comparison(db):
    result = invoke(
        make_tools(db),
        "get_period_comparison",
        start_a="2026-10-01",
        end_a="2026-10-31",
        start_b="2026-11-01",
        end_b="2026-11-30",
    )

    a = result["period_a"]
    b = result["period_b"]

    assert b["spent_cents"] == 131054

    assert result["spent_delta_cents"] == (
        b["spent_cents"] - a["spent_cents"]
    )

    assert "spent_delta_display" in result
    assert "category_deltas_display" in result


def test_identical_periods(db):
    result = invoke(
        make_tools(db),
        "get_period_comparison",
        start_a="2026-11-01",
        end_a="2026-11-30",
        start_b="2026-11-01",
        end_b="2026-11-30",
    )

    assert result["spent_delta_cents"] == 0
    assert result["income_delta_cents"] == 0
    assert result["net_delta_cents"] == 0

def test_budget_category_normalization(db):
    result = invoke(
        make_tools(db),
        "get_budget_status",
        month="2026-11",
        category=" Transport ",
    )

    rows = result["budget_status"]

    assert len(rows) == 1
    assert rows[0]["remaining_cents"] == 3460


def test_expense_category_normalization(db):
    result = invoke(
        make_tools(db),
        "get_expense_report",
        start_date="2026-11-01",
        end_date="2026-11-30",
        category=" Groceries ",
    )

    assert result["spent_cents"] == 23776


def test_weekly_expenses(db):
    result = invoke(
        make_tools(db),
        "get_expense_report",
        start_date="2026-11-23",
        end_date="2026-11-29",
    )

    assert result["spent_cents"] == 18661
    assert result["net_cents"] == 181339


def test_unknown_budget_category(db):
    result = invoke(
        make_tools(db),
        "get_budget_status",
        month="2026-11",
        category="nonexistent",
    )

    assert result["budget_status"] == []

def test_unsupported_category(db):
    result = invoke(
        make_tools(db),
        "get_expense_report",
        start_date="2026-01-01",
        end_date="2026-11-30",
        category="cryptocurrency",
    )

    assert result["error"] == "unsupported_category"
    assert result["category"] == "cryptocurrency"
    assert "spent_cents" not in result


def test_monthly_income_tool(db):
    result = invoke(
        make_tools(db),
        "get_monthly_income",
        start_month="2026-09",
        end_month="2026-10",
    )

    assert result["income_by_month"] == {
        "2026-09": 200000,
        "2026-10": 200000,
    }

    assert result["lowest_income_cents"] == 200000
    assert result["lowest_income_display"] == "2000.00 EUR"


def test_single_month_income_does_not_claim_a_comparison(db):
    result = invoke(make_tools(db), "get_monthly_income",
                    start_month="2026-09", end_month="2026-09")
    assert result["income_by_month"] == {"2026-09": 200000}
    assert "lowest_income_months" not in result
    assert "lowest_income_cents" not in result


def test_monthly_income_incomplete_month(db):
    result = invoke(
        make_tools(db),
        "get_monthly_income",
        start_month="2026-10",
        end_month="2026-11",
    )

    assert result["error"] == "invalid_month_range"


def test_monthly_income_invalid_format(db):
    result = invoke(
        make_tools(db),
        "get_monthly_income",
        start_month="invalid",
        end_month="2026-10",
    )

    assert result["error"] == "invalid_month_range"
