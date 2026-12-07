import json
from pathlib import Path

import pytest

from penny.core.db import PennyDB
from penny.finance.repository import FinancialRepository
from penny.finance.checks import run_financial_check


DATA = (
    Path(__file__).resolve().parents[1]
    / "simulation" / "datasets"
)


def load_json(filename):
    return json.loads(
        (DATA / filename).read_text(encoding="utf-8")
    )


@pytest.fixture
def db():
    database = PennyDB()
    database.initialize()

    for profile in ("A", "B"):
        config = load_json(f"profile_{profile}_config.json")
        rows = load_json(f"profile_{profile}.json")

        database.create_profile(config, config["account"])

        result = database.import_transactions(
            config["account"]["account_id"],
            rows,
            "mock_bank",
        )

        assert result["errors"] == []

    yield database
    database.close()


@pytest.mark.parametrize("profile", ["A", "B"])
def test_profile_isolation(db, profile):
    config = load_json(f"profile_{profile}_config.json")

    repo = FinancialRepository(
        db, config["account"]["account_id"]
    )

    assert repo.profile_id == profile

    budgets = repo.get_budgets("2026-11")
    goals = repo.get_savings_goals()
    contributions = repo.get_savings_contributions()

    assert all(b["profile_id"] == profile for b in budgets)
    assert all(g["profile_id"] == profile for g in goals)

    goal_ids = {g["goal_id"] for g in goals}

    assert all(
        c["goal_id"] in goal_ids for c in contributions
    )


@pytest.mark.parametrize("profile", ["A", "B"])
def test_financial_check(db, profile):
    config = load_json(f"profile_{profile}_config.json")
    transactions = load_json(f"profile_{profile}.json")

    repo = FinancialRepository(
        db, config["account"]["account_id"]
    )

    expected = run_financial_check(
        transactions=transactions,
        budgets=config["budgets"],
        savings_goals=config["savings_goals"],
        savings_contributions=config["savings_contributions"],
        as_of_date="2026-11-30",
        settings=config["settings"],
    )

    assert repo.financial_check("2026-11-30") == expected


def test_settings(db):
    repo = FinancialRepository(db, "A")
    config = load_json("profile_A_config.json")

    for key, value in config["settings"].items():
        assert repo.get_settings()[key] == value


def test_default_settings(db):
    with db.connection:
        db.connection.execute(
            "DELETE FROM settings WHERE profile_id = ?", ("A",)
        )

    settings = FinancialRepository(db, "A").get_settings()

    assert settings["warning_threshold_pct"] == 80
    assert settings["critical_threshold_pct"] == 100


def test_unknown_account(db):
    with pytest.raises(ValueError):
        FinancialRepository(db, "unknown")


def test_previous_alerts(db):
    event_key = "A:2026-11:groceries:80"

    with db.connection:
        db.connection.execute(
            """
            INSERT INTO notifications VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "N1", "A", event_key, "finance", "{}",
                "2026-11-30", "2026-11-30",
            ),
        )

        db.connection.execute(
            """
            INSERT INTO notifications VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "N2", "A", "pending-event", "finance", "{}",
                "2026-11-30", None,
            ),
        )

    assert FinancialRepository(db, "A").get_previous_alerts() == {
        event_key
    }

    assert FinancialRepository(db, "B").get_previous_alerts() == set()


def test_read_only(db):
    repo = FinancialRepository(db, "A")
    before = db.connection.total_changes

    repo.financial_check("2026-11-30")

    assert db.connection.total_changes == before