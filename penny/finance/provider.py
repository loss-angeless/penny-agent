from datetime import date, timedelta

from penny.storage.db import PennyDB
from penny.agent.tools.bank_tools import money
from penny.finance.repository import FinancialRepository
from penny.core.dialogs.preferences import Preferences


def completed_period(current_date: date, frequency: int):
    """Return the latest completed reporting period."""

    if frequency <= 0:
        raise ValueError("Invalid report frequency")

    anchor = date(1970, 1, 5)
    elapsed = (current_date - anchor).days

    end = anchor + timedelta(
        days=(elapsed // frequency) * frequency
    )

    start = end - timedelta(days=frequency)

    return start.isoformat(), end.isoformat()


class FinancialEventProvider:
    """Generate deterministic financial candidate events."""

    async def collect(self, context) -> list[dict]:
        if context.stale or context.history_incomplete:
            return []

        db = PennyDB(context.database)

        try:
            repo = FinancialRepository(db, context.account_id)
            preferences = Preferences(db, context.account_id)
            settings = repo.get_settings()
            result = repo.financial_check(
                context.current_date.isoformat()
            )

            currency = db.get_account_info(context.account_id)["currency"]
            events = []
            for event in result["budget_alerts"] if preferences.state('budget')['enabled'] else []:
                facts = dict(event["facts"])
                facts["type"] = "budget_alert"
                for field in ("limit", "spent", "remaining"):
                    facts[f"{field}_display"] = money(facts[f"{field}_cents"], currency)
                events.append({**event, "feature": "budget", "facts": facts})

            return events

        finally:
            db.close()
