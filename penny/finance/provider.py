from datetime import date, timedelta

from penny.storage.db import PennyDB
from penny.agent.tools.bank_tools import money
from penny.finance.repository import FinancialRepository
from penny.core.dialogs.preferences import Preferences


def completed_period(current_date: date, frequency: int):
    """Return the latest completed reporting period."""

    if frequency <= 0:
        raise ValueError("Invalid report frequency")

    # The anchor is a Monday; a seven-day frequency yields Monday-to-Monday boundaries.
    anchor = date(1970, 1, 5)
    elapsed = (current_date - anchor).days

    # Floor the elapsed days to the latest completed period; do not include the current period.
    end = anchor + timedelta(
        days=(elapsed // frequency) * frequency
    )

    start = end - timedelta(days=frequency)

    return start.isoformat(), end.isoformat()


class FinancialEventProvider:
    """Generate deterministic financial candidate events."""

    # The provider produces candidates, while the proactive engine decides and delivers.
    async def collect(self, context) -> list[dict]:
        # Do not generate autonomous budget candidates from stale or incomplete bank history.
        if context.stale or context.history_incomplete:
            return []

        db = PennyDB(context.database)

        try:
            # Load the account-scoped repository and the current user preferences.
            repo = FinancialRepository(db, context.account_id)
            preferences = Preferences(db, context.account_id)
            settings = repo.get_settings()
            result = repo.financial_check(
                context.current_date.isoformat()
            )

            currency = db.get_account_info(context.account_id)["currency"]
            events = []
            # Only propose budget alerts when budget monitoring is enabled.
            for event in result["budget_alerts"] if preferences.state('budget')['enabled'] else []:
                # Copy the facts and add canonical display amounts without altering the raw integer cents.
                facts = dict(event["facts"])
                facts["type"] = "budget_alert"
                for field in ("limit", "spent", "remaining"):
                    facts[f"{field}_display"] = money(facts[f"{field}_cents"], currency)
                events.append({**event, "feature": "budget", "facts": facts})

            # Confirmed recurring reports now follow the commitment path, not this provider.
            return events

        # Close this per-check database connection even if a calculation fails.
        finally:
            db.close()
