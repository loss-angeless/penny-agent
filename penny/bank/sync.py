"""Synchronize Penny's ledger from the mock bank through MCP."""
from datetime import date, timedelta

from penny.bank.client import call_bank


async def sync_transactions(session, db, account_id: str, current_date: date):
    # The bank uses an exclusive end date, so include current_date by adding a day.
    response = await call_bank(session, "get_transactions", {
        "account_id": account_id,
        "start_date": "0001-01-01",
        "end_date": (current_date + timedelta(days=1)).isoformat(),
    })

    # FastMCP wraps non-object results in a structured `result` field.
    rows = response.get("result")
    if not isinstance(rows, list):
        raise ValueError("The bank returned an invalid transaction list")

    savings = await call_bank(session, 'get_savings', {'account_id': account_id})
    transfers = savings.get('transfers')
    if not isinstance(transfers, list):
        raise ValueError('The bank returned an invalid savings transfer list')
    # Keep savings transfers on the same date boundary as the transactions.
    visible = []
    for row in transfers:
        try:
            posted = date.fromisoformat(row['posted_at'])
            if posted.isoformat() != row['posted_at']:
                raise ValueError
        except (TypeError, KeyError, ValueError) as exc:
            raise ValueError('Invalid savings transfer date') from exc
        if posted <= current_date:
            visible.append(row)

    # The ledger handles duplicate transactions, so a sync can fetch the full history.
    imported = db.import_transactions(account_id, rows, "mock_bank")
    if imported["errors"]:
        raise ValueError(f"Bank synchronization failed: {imported['errors']}")
    db.import_savings_transfers(account_id, visible)
    return imported
