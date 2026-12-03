"""Synchronize Penny's ledger from the mock bank through MCP."""
from contextlib import asynccontextmanager
from datetime import date, timedelta
import json

from penny.bank.client import call_bank, connect_bank
from revoloot.store import MockBankStore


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


@asynccontextmanager
async def synced_bank(session_path, db, account_id, current_date):
    """Open Revoloot, update Penny's ledger, and keep MCP open for the caller."""
    bank_path = session_path / "bank.db"
    if not bank_path.is_file():
        raise FileNotFoundError("Bank database is missing")

    bank = MockBankStore(bank_path)
    try:
        bank.set_date(current_date)
    finally:
        bank.close()

    async with connect_bank(bank_path) as mcp:
        await sync_transactions(mcp, db, account_id, current_date)
        sync_file = session_path / "bank_sync.json"
        sync_file.write_text(json.dumps({"date": current_date.isoformat()}), encoding="utf-8")
        yield mcp
