# Finance

Eugenio’s calculation and monitoring modules go here. The financial logic is not implemented here yet.

## Proactive integration

Eugenio owns the calculations and monitoring. Add a Python provider with `async collect(context) -> list[dict]`; each event has `source`, a stable `event_id`, and JSON-safe `facts`. `context` provides the account ID, date, session database path, stale-data flag, last bank sync date and incomplete-CSV flag. Money is integer cents; include formatted amounts when useful. Register a provider in `penny/core/proactive.py` only when it is ready. Do not send Telegram messages or add another MCP server. The registry starts empty.
