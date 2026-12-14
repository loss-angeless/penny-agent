"""Read-only bank tools for the shared agent."""
from datetime import date, timedelta

from langchain_core.tools import tool

from penny.bank.client import call_bank


def money(cents, currency="EUR"):
    sign = "-" if cents < 0 else ""
    return f"{sign}{abs(cents) // 100}.{abs(cents) % 100:02d} {currency}"


def bank_tools(db, session, account_id, clock, stale=None):
    """Return tools bound to one account and the current application clock."""

    def warning(result):
        if stale:
            result["data_warning"] = stale
        return result

    @tool
    async def get_account_info() -> dict:
        """Get account information for the current user."""
        account = (await call_bank(session, "get_account_info", {"account_id": account_id})
                   if session is not None else db.get_account_info(account_id))
        if "opening_balance_cents" in account:
            account["opening_balance_display"] = money(account.pop("opening_balance_cents"), account["currency"])
        return warning(account)

    @tool
    async def get_balance() -> dict:
        """Get the current balance of the user's account in cents."""
        balance = db.get_balance(account_id)
        balance["balance_display"] = money(balance["balance_cents"], balance["currency"])
        del balance["balance_cents"]
        return warning(balance)

    @tool
    async def get_savings_status() -> dict:
        """Get the user's savings pot balance from the bank."""
        if session is None:
            return {'error': 'bank_unavailable'}
        savings = await call_bank(session, 'get_savings', {'account_id': account_id})
        return {'savings_balance_display': money(savings['balance_cents'], savings['currency'])}

    @tool
    async def get_transactions(start_date: str, end_date: str | None = None, category: str | None = None) -> dict:
        """List individual transactions, not totals or spending reports.
        For any question asking how much was spent or earned, use get_expense_report instead.
        Both dates are inclusive. For one day, pass only start_date. Use YYYY-MM-DD.
        """
        # Users give inclusive dates, while the database expects an exclusive end.
        end = min(date.fromisoformat(end_date or start_date) + timedelta(days=1), clock["date"] + timedelta(days=1))
        start = date.fromisoformat(start_date)
        if start >= end:
            return warning({"error": "invalid_or_future_period"})
        scope = {"period_start": start.isoformat(),
                 "period_end_inclusive": (end - timedelta(days=1)).isoformat()}
        if category is not None:
            scope["category"] = category
        rows = db.get_transactions(account_id, start_date, end.isoformat(), category)
        for row in rows:
            row["amount_display"] = money(row["amount_cents"], row["currency"])
            del row["amount_cents"]
        return warning({"transactions": rows, **scope})

    @tool
    async def get_recent_transactions(days: int = 7, limit: int = 5) -> dict:
        """List up to five recent individual transactions from completed days.

        Use for individual transactions only, not for totals. Days must be 1-90;
        limit must be 1-5. Amounts, dates, types and descriptions belong together.
        """
        if type(days) is not int or not 1 <= days <= 90 or type(limit) is not int or not 1 <= limit <= 5:
            return warning({'error': 'invalid_range'})
        end = clock['date']
        start = end - timedelta(days=days)
        rows = db.get_transactions(account_id, start.isoformat(), end.isoformat())
        rows = sorted(rows, key=lambda row: (row['posted_at'], row['transaction_id']), reverse=True)[:limit]
        for row in rows:
            row['amount_display'] = money(row.pop('amount_cents'), row['currency'])
        return warning({'transactions': rows, 'period_start': start.isoformat(),
                        'period_end_inclusive': (end - timedelta(days=1)).isoformat()})

    return [get_account_info, get_balance, get_transactions, get_recent_transactions, get_savings_status]
