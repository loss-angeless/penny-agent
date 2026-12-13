# Revoloot mock bank

![Revoloot logo](logo.png)

Revoloot is a fictional bank for Penny. It stores synthetic accounts,
transactions and savings transfers in SQLite and exposes bank operations through
a local [Model Context Protocol](https://modelcontextprotocol.io/) (MCP) server.
It has no connection to a real bank.

## How Penny uses it

During Telegram setup, Penny creates a bank from the configured synthetic profile
and transaction history. The simulator creates a separate bank for each run.
Penny's [MCP client](../penny/bank/client.py) starts the server as a local
subprocess and selects its database with `PENNY_BANK_DB_PATH`.

Penny can call bank tools through MCP. It also synchronizes transactions into
its own SQLite ledger, which financial analysis tools use. The two databases
are separate. Savings deposits and withdrawals require user confirmation.

Revoloot stores a bank clock that controls transaction visibility. The simulator
advances that clock as its scenario progresses.

## MCP tools

| Tool | Purpose |
| --- | --- |
| `get_account_info` | Read account details. |
| `get_balance` | Read the current balance. |
| `get_transactions` | List transactions within a date range. |
| `get_savings` | Read the savings balance and transfer history. |
| `transfer_savings` | Deposit to or withdraw from savings. |

## Files

| File | Purpose |
| --- | --- |
| [server.py](server.py) | Defines the five MCP tools and runs the server over standard input and output. |
| [store.py](store.py) | Manages the bank's SQLite tables, clock, transactions and savings transfers. |
| [bootstrap.py](bootstrap.py) | Creates a bank database from a synthetic profile and CSV or JSON history. It does not overwrite an existing database. |
| `__init__.py` | Marks Revoloot as a Python package. |
| [logo.png](logo.png) | Revoloot logo. |
| `README.md` | This package guide. |

Penny normally starts the MCP server itself. For a standalone server, set
`PENNY_BANK_DB_PATH` to an initialized Revoloot database and run
`python -m revoloot.server`. Standard output is reserved for MCP messages.
