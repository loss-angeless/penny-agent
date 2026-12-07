"""Synchronize Penny's ledger from the mock bank through MCP."""
from datetime import date, timedelta

from penny.bank.client import call_bank


async def sync_transactions(session, db, account_id: str, current_date: date):
    response = await call_bank(session, "get_transactions", {
        "account_id": account_id,
        "start_date": "0001-01-01",
        "end_date": (current_date + timedelta(days=1)).isoformat(),
    })

    # FastMCP wraps non-object results in a structured `result` field.
    rows = response.get("result")
    if not isinstance(rows, list):
        raise ValueError("The bank returned an invalid transaction list")

    imported = db.import_transactions(account_id, rows, "mock_bank")
    if imported["errors"]:
        raise ValueError(f"Bank synchronization failed: {imported['errors']}")
    return imported
