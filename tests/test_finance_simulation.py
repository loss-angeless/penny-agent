
import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from penny.core.db import PennyDB
from penny.core.checkin import Checkin
from penny.core.preferences import Preferences
from simulation import runner

from tests.test_finance_repository import db


class FakeBank:
    def set_date(self, current_date):
        self.current_date = current_date


class FakeService:
    def handle_day(self, current_date):
        return {"date": current_date.isoformat()}


class FakeDecider:
    def __init__(self, event_type):
        self.event_type = event_type
        self.calls = []

    async def choose(self, candidates, day, stale, last_sync):
        self.calls.append(candidates)

        for candidate in candidates:
            event_id = candidate["event_id"]

            if self.event_type == "report":
                matches = ":report:" in event_id
            else:
                matches = ":report:" not in event_id

            if matches:
                return {
                    "status": "ready",
                    "event_id": event_id,
                    "message": "Financial notification",
                }

        return {"status": "skipped"}


@pytest.fixture
def simulation_db(db, tmp_path):
    database = PennyDB(tmp_path / "state.db")
    db.connection.backup(database.connection)

    yield database

    database.close()


def run_days(
    database, tmp_path, monkeypatch,
    start, duration, decider, sync_errors=None,
):
    async def fake_sync(*args, **kwargs):
        return {
            "imported": 0,
            "skipped_duplicates": 0,
            "errors": sync_errors or [],
        }

    monkeypatch.setattr(
        runner, "sync_transactions", fake_sync
    )

    scenario = SimpleNamespace(
        account={"account_id": "A"},
        start=start,
        duration_days=duration,
        events_by_day={},
    )

    checkin = Preferences(database, "A")
    with database.connection:
        checkin.set_state('report', enabled=1, weekly_limit=10)
        checkin.set_state('budget', enabled=1, weekly_limit=10)

    results = []

    asyncio.run(runner._run_days(
        scenario=scenario,
        service=FakeService(),
        db=database,
        bank=FakeBank(),
        session=None,
        output=SimpleNamespace(path=tmp_path),
        results=results,
        agent=None,
        clock={"date": start},
        checkin=checkin,
        decider=decider,
    ))

    return results


def test_simulation_collects_real_budget_alerts(
    simulation_db, tmp_path, monkeypatch,
):
    with simulation_db.connection:
        simulation_db.connection.execute(
            "UPDATE budgets SET limit_cents = 1"
        )

    results = run_days(
        simulation_db,
        tmp_path,
        monkeypatch,
        date(2026, 11, 30),
        1,
        FakeDecider("budget"),
    )

    collections = [
        row for row in results
        if row["type"] == "provider_collection"
    ]

    assert len(collections) == 1
    assert collections[0]["errors"] == []

    assert any(
        ":report:" not in item["event_id"]
        for item in collections[0]["candidates"]
    )

    assert any(
        row["type"] == "checkin"
        and row["response"]["status"] == "recorded"
        for row in results
    )


def test_simulation_records_periodic_report_once(
    simulation_db, tmp_path, monkeypatch,
):
    results = run_days(
        simulation_db,
        tmp_path,
        monkeypatch,
        date(2026, 12, 1),
        2,
        FakeDecider("report"),
    )

    recorded = [
        row["response"]
        for row in results
        if row["type"] == "checkin"
        and row["response"]["status"] == "recorded"
        and ":report:" in row["response"]["event_id"]
    ]

    assert len(recorded) == 1

    count = simulation_db.connection.execute(
        """
        SELECT COUNT(*)
        FROM checkin_sent
        WHERE account_id = ?
        AND event_id = ?
        """,
        ("A", recorded[0]["event_id"]),
    ).fetchone()[0]

    assert count == 1


def test_simulation_skips_stale_financial_events(
    simulation_db, tmp_path, monkeypatch,
):
    results = run_days(
        simulation_db,
        tmp_path,
        monkeypatch,
        date(2026, 12, 1),
        1,
        FakeDecider("report"),
        sync_errors=["Bank unavailable"],
    )

    collections = [
        row for row in results
        if row["type"] == "provider_collection"
    ]

    assert len(collections) == 1
    assert collections[0]["errors"] == []
    assert collections[0]["candidates"] == []

    assert not any(
        row["type"] == "checkin"
        and row["response"]["status"] == "recorded"
        for row in results
    )
