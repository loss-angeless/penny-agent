from datetime import date, timedelta

from penny.core.db import PennyDB
from penny.finance.checks import run_financial_check


class FinancialRepository:

    def __init__(self, db: PennyDB, account_id: str):
        self.db = db
        self.account_id = account_id
        self.profile_id = db.get_account_info(account_id)["profile_id"]

    def _query(self, sql: str, params: tuple) -> list[dict]:
        return [
            dict(row)
            for row in self.db.connection.execute(sql, params)
        ]

    def get_transactions(self, start_date, end_date, category=None):
        return self.db.get_transactions(
            self.account_id, start_date, end_date, category
        )

    def get_budgets(self, month: str) -> list[dict]:
        rows = self._query(
            """
            SELECT * FROM budgets
            WHERE profile_id = ? AND month = ?
            ORDER BY category
            """,
            (self.profile_id, month),
        )
        if self.db.connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recurring_budget_versions'").fetchone():
            version = self.db.connection.execute("SELECT allocations FROM recurring_budget_versions WHERE profile_id=? AND effective_month<=? ORDER BY effective_month DESC LIMIT 1", (self.profile_id, month)).fetchone()
            if version:
                import json
                return [{"profile_id": self.profile_id, "month": month, "category": category, "limit_cents": limit}
                        for category, limit in sorted(json.loads(version[0]).items())]
        return rows

    def get_savings_goals(self) -> list[dict]:
        return self._query(
            """
            SELECT * FROM savings_goals
            WHERE profile_id = ?
            ORDER BY goal_id
            """,
            (self.profile_id,),
        )

    def get_savings_contributions(self) -> list[dict]:
        return self._query(
            """
            SELECT c.*
            FROM savings_contributions c
            JOIN savings_goals g ON c.goal_id = g.goal_id
            WHERE g.profile_id = ?
            ORDER BY c.date, c.contribution_id
            """,
            (self.profile_id,),
        )

    def get_settings(self) -> dict:
        defaults = {
            "warning_threshold_pct": 80,
            "critical_threshold_pct": 100,
            "report_frequency_days": 7,
            "notifications_enabled": 1,
        }

        rows = self._query(
            "SELECT * FROM settings WHERE profile_id = ?",
            (self.profile_id,),
        )

        settings = {**defaults, **(rows[0] if rows else {})}
        if self.db.connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='proactive_preferences'").fetchone():
            preferences = self._query("SELECT * FROM proactive_preferences WHERE account_id=?", (self.account_id,))
            for item in preferences:
                if item['feature'] == 'report': settings['report_frequency_days'] = item['frequency_days']
                if item['feature'] == 'budget':
                    settings['warning_threshold_pct'] = item['warning_pct']
                    settings['critical_threshold_pct'] = item['critical_pct']
        return settings

    def get_previous_alerts(self) -> set[str]:
        rows = self._query(
            """
            SELECT event_key FROM notifications
            WHERE profile_id = ? AND sent_at IS NOT NULL
            """,
            (self.profile_id,),
        )

        return {row["event_key"] for row in rows}

    def financial_check(self, as_of_date: str) -> dict:
        current = date.fromisoformat(as_of_date)
        start = current.replace(day=1).isoformat()
        end = (current + timedelta(days=1)).isoformat()

        return run_financial_check(
            transactions=self.get_transactions(start, end),
            budgets=self.get_budgets(current.strftime("%Y-%m")),
            savings_goals=self.get_savings_goals(),
            savings_contributions=self.get_savings_contributions(),
            as_of_date=as_of_date,
            settings=self.get_settings(),
            previous_alerts=self.get_previous_alerts(),
        )
