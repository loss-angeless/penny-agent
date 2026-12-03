# Revoloot mock bank

![Revoloot logo](logo.png)

Revoloot is Penny's fictional mock bank. It uses synthetic accounts and transactions for development and simulation. It is not connected to a real bank.

Set `PENNY_BANK_DB_PATH` to an initialized Revoloot database, then run `python -m revoloot.server` for MCP stdio transport. The server reads the bank database, not Penny's ledger. Keep stdout free for the MCP protocol. `penny.bank.client.connect_bank` starts the server and opens a client session.

The simulated bank clock controls which transactions and balance are visible. The simulation advances it each day. The server offers account information, balance and transaction tools.

The transaction contract keeps `mock_bank` as the source and import channel code. Revoloot is the bank's name; existing datasets and databases do not need migration.
