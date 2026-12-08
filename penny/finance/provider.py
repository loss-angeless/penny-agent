from datetime import date, timedelta

from penny.storage.db import PennyDB
from penny.agent.tools.bank_tools import money
from penny.finance.repository import FinancialRepository
from penny.finance.calculations import compute_expense_report
from penny.core.preferences import Preferences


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
            from penny.proactive.memory import Autonomy
            autonomous = Autonomy(db, context.account_id).state()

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

            frequency = autonomous["report_days"]

            start, end = completed_period(
                context.current_date, frequency
            )

            rows = repo.get_transactions(start, end)
            report = compute_expense_report(rows, start, end)

            if report["transaction_count"] > 0:
                event_id = (
                    f"{repo.profile_id}:report:{start}:{end}"
                )

                events.append({
                    "source": "finance",
                    "feature": "report",
                    "event_id": event_id,
                    "facts": {
                        "type": "periodic_report",
                        "frequency_days": frequency,
                        "period_start": start,
                        "period_end_inclusive": (
                            date.fromisoformat(end)
                            - timedelta(days=1)
                        ).isoformat(),
                        "report": report,
                        "income_display": money(
                            report["income_cents"], currency
                        ),
                        "spent_display": money(
                            report["spent_cents"], currency
                        ),
                        "withdrawals_display": money(
                            report["withdrawals_cents"], currency
                        ),
                        "net_display": money(
                            report["net_cents"], currency
                        ),
                        "category_totals_display": {
                            category: money(amount, currency)
                            for category, amount
                            in report["spent_by_category"].items()
                        },
                    },
                })

            return events

        finally:
            db.close()
