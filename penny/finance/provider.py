from penny.core.db import PennyDB
from penny.finance.repository import FinancialRepository


class FinancialEventProvider:
    """Generate deterministic financial candidate events."""

    async def collect(self, context) -> list[dict]:
        # Avoid alerts based on unreliable transaction history.
        if context.stale or context.history_incomplete:
            return []

        db = PennyDB(context.database)

        try:
            repo = FinancialRepository(db, context.account_id)

            settings = repo.get_settings()

            if not settings.get("notifications_enabled", True):
                return []

            result = repo.financial_check(
                context.current_date.isoformat()
            )

            return result["budget_alerts"]

        finally:
            db.close()