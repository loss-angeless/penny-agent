# Penny package

This package contains Penny's Telegram interface, conversational agent, financial
services and proactive cycle. Telegram and the [simulator](../simulation/README.md)
use shared services, but they are separate entry points.

Start Penny from the project root using `python -m penny --config <config.yml>`.
The [project README](../README.md) explains setup and gives the commands for
Telegram and each simulation profile.

## Package guide

| Package | Purpose |
| --- | --- |
| [agent/](agent/) | LangGraph conversation, guardrails, evidence checks, tools and proactive skills. |
| [bank/](bank/) | MCP client, transaction import and synchronization with Revoloot. |
| [core/](core/) | Shared services, configuration, setup wizard, sessions, budgets and savings dialogs. |
| [documents/](documents/) | Text extraction, OCR, document review, queries and bill reminders. |
| [finance/](finance/) | Financial calculations, budgets, alerts and data access. |
| [proactive/](proactive/) | Scheduled checks, confirmed commitments, decisions and message delivery. |
| [resources/](resources/) | SQLite schema and shared category definitions. |
| [storage/](storage/) | Penny's SQLite access, data validation and migrations. |
| [telegram_bot/](telegram_bot/) | Telegram handlers and private chat ID lookup. |

`__main__.py` reads the YAML configuration and starts Telegram or the simulator.
`__init__.py` marks the directory as a Python package.

## Agent and tools

[agent/graph.py](agent/graph.py) builds the LangGraph conversation.
[agent/guardrails.py](agent/guardrails.py) checks inputs and outputs, and
[agent/evidence.py](agent/evidence.py) helps verify claims against tool results.
The [tools](agent/tools/) connect the agent to bank data, financial analysis,
documents, preferences and skills.

The Markdown files in [agent/skills/](agent/skills/) guide the proactive model.
The cycle reads their index and loads the selected skill when needed. These files
are part of Penny's runtime.

## Bank and shared services

[bank/client.py](bank/client.py) starts a local MCP session with
[Revoloot](../revoloot/README.md). [bank/sync.py](bank/sync.py) copies available
bank transactions into Penny's ledger. Some tools call the bank through MCP,
while many financial analyses use the synchronized SQLite data.

[core/wizard.py](core/wizard.py) manages the initial Telegram setup.
[core/session.py](core/session.py) creates or resumes a session.
[core/services.py](core/services.py) exposes shared interactions.
[core/preferences.py](core/preferences.py) handles settings and budget dialogs,
and [core/savings.py](core/savings.py) handles savings actions, including
confirmation before a transfer.

## Documents and finances

[documents/ingestion/](documents/ingestion/) extracts PDF text or uses OCR for
scanned pages and images. It proposes document fields and saves them for review.
The user can correct, confirm or reject a proposal. Confirmation does not pay a bill.
[documents/review.py](documents/review.py) manages review, while queries,
payment status and reminders are handled by the corresponding files in
[documents/](documents/). Run `python -m penny.documents.setup_ocr` to prepare
the English and Italian OCR language data.

[finance/calculations.py](finance/calculations.py) calculates spending, income
and comparisons. The other files handle budgets, alerts, financial checks,
database queries and candidates for the proactive cycle.

## Proactive cycle

[proactive/scheduler.py](proactive/scheduler.py) schedules wakes and manages
delivery through a persistent outbox. At a wake, due confirmed commitments take
priority. Otherwise the separate proactive path can use skills, preferences,
recent history and tools to decide whether to send a message or stay silent.
[proactive/commitments.py](proactive/commitments.py) and
[proactive/commitment_dialog.py](proactive/commitment_dialog.py) manage
reminders, recurring reports and alerts requested by the user.

## Storage and Telegram

[storage/db.py](storage/db.py) manages Penny's SQLite database. Its schema is in
[resources/schema.sql](resources/schema.sql), and
[resources/categories.json](resources/categories.json) provides the shared
financial categories. Revoloot uses a separate bank database.

[telegram_bot/bot.py](telegram_bot/bot.py) handles messages, commands and
uploads. [telegram_bot/chat_id.py](telegram_bot/chat_id.py) helps identify the
private chat during setup.

For diagrams of these flows, see the [architecture overview](../docs/diagrams/01_Penny_Project_Overview.md)
and the linked detailed diagrams.
