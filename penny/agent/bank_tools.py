"""Read-only bank tools for the shared agent."""
from datetime import date, timedelta

from langchain_core.tools import tool

from penny.bank.client import call_bank
from penny.bank.sync import sync_transactions


def money(cents, currency="EUR"):
    sign = "-" if cents < 0 else ""
    return f"{sign}{abs(cents) // 100}.{abs(cents) % 100:02d} {currency}"


def bank_tools(db, session, account_id, clock, stale=None):
    """Return tools bound to one account and the current application clock."""

    async def refresh():
        if session is None:
            return None
        return await sync_transactions(session, db, account_id, clock["date"])

    def warning(result):
        if stale:
            result["data_warning"] = stale
        return result

    @tool
    async def get_account_info() -> dict:
        """Get account information for the current user."""
        await refresh()
        account = (await call_bank(session, "get_account_info", {"account_id": account_id})
                   if session is not None else db.get_account_info(account_id))
        if "opening_balance_cents" in account:
            account["opening_balance_display"] = money(account.pop("opening_balance_cents"), account["currency"])
        return warning(account)

    @tool
    async def get_balance() -> dict:
        """Get the current balance of the user's account in cents."""
        await refresh()
        balance = db.get_balance(account_id)
        balance["balance_display"] = money(balance["balance_cents"], balance["currency"])
        del balance["balance_cents"]
        return warning(balance)

    @tool
    async def get_transactions(start_date: str, end_date: str | None = None, category: str | None = None) -> dict:
        """List individual transactions, not totals or spending reports.
        For any question asking how much was spent or earned, use get_expense_report instead.
        Both dates are inclusive. For one day, pass only start_date. Use YYYY-MM-DD.
        """
        await refresh()
        end = min(date.fromisoformat(end_date or start_date) + timedelta(days=1), clock["date"] + timedelta(days=1))
        if date.fromisoformat(start_date) >= end:
            return warning({"transactions": []})
        rows = db.get_transactions(account_id, start_date, end.isoformat(), category)
        for row in rows:
            row["amount_display"] = money(row["amount_cents"], row["currency"])
            del row["amount_cents"]
        return warning({"transactions": rows})

    return [get_account_info, get_balance, get_transactions]
