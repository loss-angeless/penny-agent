"""Single MCP stdio server. PENNY_BANK_DB_PATH selects the mock bank."""
import os
import logging
from pathlib import Path
from mcp.server.fastmcp import FastMCP
from revoloot.store import MockBankStore

mcp = FastMCP("Revoloot")
logging.getLogger("mcp.server.lowlevel.server").setLevel(logging.WARNING)

def _db():
    path = os.environ.get("PENNY_BANK_DB_PATH")
    if not path:
        raise RuntimeError("Set PENNY_BANK_DB_PATH explicitly")
    if not Path(path).is_file():
        raise FileNotFoundError("The mock bank database does not exist")
    return MockBankStore(path)

@mcp.tool()
def get_balance(account_id: str) -> dict:
    """Return the account balance in cents."""
    db = _db()
    try: return db.get_balance(account_id)
    finally: db.close()

@mcp.tool()
def get_transactions(account_id: str, start_date: str, end_date: str, category: str | None = None) -> list[dict]:
    """Return transactions from start_date inclusive to end_date exclusive, using ISO dates."""
    db = _db()
    try: return db.get_transactions(account_id, start_date, end_date, category)
    finally: db.close()

@mcp.tool()
def get_account_info(account_id: str) -> dict:
    """Return account information."""
    db = _db()
    try: return db.get_account_info(account_id)
    finally: db.close()

if __name__ == "__main__":
    mcp.run(transport="stdio")
