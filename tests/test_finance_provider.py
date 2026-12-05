import asyncio
from datetime import date

import pytest

from penny.core.db import PennyDB
from penny.core.proactive import (
    CheckContext,
    ProactiveStore,
    normalize_candidate,
    get_providers,
)
from penny.finance.provider import FinancialEventProvider
from penny.finance.repository import FinancialRepository
from tests.test_finance_repository import db
from penny.core.checkin import Checkin


@pytest.fixture
def database_path(db, tmp_path):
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

    assert collect(
        database_path, account_id=profile
    ) == expected


@pytest.mark.parametrize(
    "field", ["stale", "history_incomplete"]
)
def test_unreliable_data(database_path, field):
    assert collect(database_path, **{field: True}) == []


def test_notifications_disabled(database_path):
    database = PennyDB(database_path)

    try:
        with database.connection:
            database.connection.execute(
                "UPDATE settings SET notifications_enabled=0 "
                "WHERE profile_id='A'"
            )
    finally:
        database.close()

    assert collect(database_path) == []


def test_scheduler_deduplication(database_path):
    database = PennyDB(database_path)

    try:
        with database.connection:
            database.connection.execute(
                """
                UPDATE budgets
                SET limit_cents = 1
                WHERE profile_id = 'A'
                AND month = '2026-11'
                """
            )
    finally:
        database.close()

    events = collect(database_path)
    assert events

    event = normalize_candidate(events[0])
    event_id = event["event_id"]

    database = PennyDB(database_path)

    try:
        Checkin(database, "A").set_state(
            enabled=1,
            weekly_limit=3,
        )   
        store = ProactiveStore(database, "A")
        day = date(2026, 11, 30)

        assert not store.known(event_id)
        assert store.reserve(day, event_id, "Budget alert")
        assert store.known(event_id)
        assert not store.reserve(day, event_id, "Duplicate")
    finally:
        database.close()

    reopened = PennyDB(database_path)

    try:
        assert ProactiveStore(reopened, "A").known(event_id)
    finally:
        reopened.close()