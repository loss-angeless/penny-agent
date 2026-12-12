# Finance

This package implements deterministic financial calculations, monitoring and the financial event provider. See the [project architecture overview](../../docs/diagrams/01_Penny_Project_Overview.md).

## Proactive integration

The registered provider implements `async collect(context) -> list[dict]`; events carry their category, source, stable event ID and JSON-safe facts. It reads the shared database, respects independently configured report and budget categories and does not send Telegram messages directly.
