import asyncio
from datetime import date

import pytest

from penny.storage.db import PennyDB
from penny.proactive.cycle.decision import (
    CheckContext,
    normalize_candidate,
    get_providers,
)
from penny.finance.provider import FinancialEventProvider
from penny.finance.repository import FinancialRepository
from tests.test_finance_repository import db
from penny.core.dialogs.preferences import Preferences
from penny.finance.provider import completed_period
from penny.finance.calculations import compute_expense_report
from tests.test_finance_tools import make_tools, invoke


@pytest.fixture
def database_path(db, tmp_path):
    preferences = Preferences(db, 'A')
    with db.connection:
        for account in ('A', 'B'):
            pref = Preferences(db, account)
            pref.set_state('report', enabled=1)
            pref.set_state('budget', enabled=1)
    path = tmp_path / "finance.sqlite"
    target = PennyDB(path)

    try:
        db.connection.backup(target.connection)
    finally:
        target.close()

    return path


def collect(path, **overrides):
    args = {
        "account_id": "A",
        "current_date": date(2026, 11, 30),
        "database": path,
        "stale": False,
        "last_bank_sync": "2026-11-30",
    }

    context = CheckContext(**{**args, **overrides})

    return asyncio.run(
        FinancialEventProvider().collect(context)
    )


def test_registered_provider():
    assert any(
        isinstance(p, FinancialEventProvider)
        for p in get_providers()
    )


@pytest.mark.parametrize("profile", ["A", "B"])
def test_provider_consistency(database_path, profile):
    database = PennyDB(database_path)

    try:
        repo = FinancialRepository(database, profile)
        expected = repo.financial_check(
            "2026-11-30"
        )["budget_alerts"]
    finally:
        database.close()

        events = collect(database_path, account_id=profile)

    alerts = [
        event for event in events
        if event["facts"].get("type") != "periodic_report"
    ]

    assert len(alerts) == len(expected)
    for alert, original in zip(alerts, expected):
        assert alert["event_id"] == original["event_id"]
        assert alert["source"] == original["source"]
        assert all(alert["facts"][key] == value for key, value in original["facts"].items())
        assert alert["facts"]["type"] == "budget_alert"
        for field in ("limit", "spent", "remaining"):
            assert alert["facts"][f"{field}_display"].endswith(" EUR")


@pytest.mark.parametrize(
    "field", ["stale", "history_incomplete"]
)
def test_unreliable_data(database_path, field):
    assert collect(database_path, **{field: True}) == []


def test_categories_disabled(database_path):
    database = PennyDB(database_path)

    try:
        prefs = Preferences(database, 'A')
        with database.connection:
            prefs.set_state('budget', enabled=0)
            prefs.set_state('report', enabled=0)
    finally:
        database.close()

    assert collect(database_path) == []


@pytest.mark.parametrize('enabled', [True, False])
def test_provider_respects_budget_configuration(database_path, enabled):
    database = PennyDB(database_path)
    try:
        prefs = Preferences(database, 'A')
        with database.connection:
            prefs.set_state('budget', enabled=enabled)
            database.connection.execute("UPDATE budgets SET limit_cents=1 WHERE profile_id='A' AND month='2026-11'")
    finally:
        database.close()
    events = collect(database_path)
    assert bool(events) == enabled
    assert all(event['feature'] == 'budget' for event in events)


def get_reports(events):
    return [
        event for event in events
        if event["facts"].get("type") == "periodic_report"
    ]


def test_completed_period():
    assert completed_period(date(2026, 11, 30), 7) == (
        "2026-11-23", "2026-11-30"
    )


def test_stable_period():
    assert completed_period(date(2026, 11, 30), 7) == (
        completed_period(date(2026, 12, 1), 7)
    )


def test_custom_frequency():
    start, end = completed_period(date(2026, 11, 30), 14)

    assert (
        date.fromisoformat(end) - date.fromisoformat(start)
    ).days == 14


def test_periodic_report(database_path):
    reports = get_reports(collect(database_path))
    assert reports == []


def test_report_remains_available_on_demand(database_path):
    database = PennyDB(database_path)

    try:
        result = invoke(
            make_tools(database),
            "get_expense_report",
            start_date="2026-11-23",
            end_date="2026-11-29",
        )
    finally:
        database.close()

    assert result['start'] == '2026-11-23'
    assert result['end'] == '2026-11-30'


def test_no_report_without_transactions(database_path):
    events = collect(
        database_path,
        current_date=date(2030, 1, 1),
    )

    assert get_reports(events) == []
