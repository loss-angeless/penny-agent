# MCP server

Set `PENNY_BANK_DB_PATH` to an initialized mock bank database, then run `python -m mock_bank.server` for stdio transport. The server reads the bank database, not Penny's ledger. Do not send diagnostic text to stdout. `penny.bank.client.connect_bank` starts a local server and opens a client session; `call_bank` calls its tools.

The bank clock stored in the mock bank controls which transactions and balance are visible. Simulation advances that clock each day. The three bank tools are available; registering Finance and Documents tools is still future work.
