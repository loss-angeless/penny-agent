# Penny — Giuseppe Rudi’s personal plan

> **Required before starting:** Read the [shared project overview](00_Project_Overview.md) carefully. It explains the intended end-to-end flows and is the shared target when older handoff notes below are inconsistent. Verify behaviour in your own area; do not assume the target is already working.

**Agent:** Penny · **Repository:** `penny-agent`

**Role:** Core Infrastructure, Mock Bank, MCP Server, Telegram & Onboarding  
**Goal:** Deliver a small but stable base so Eugenio and Lorenzo can connect their modules without rewriting the project.

> **The calendar is in a separate note:** [Shared calendar](00_Shared_Calendar.md). This note explains **what to build**, **what to share with the others** and **what to integrate later**; it does not repeat the daily schedule.

## Current handoff

Penny has the Telegram wizard, Revoloot MCP, a shared LangGraph loop and check-in settings. The scheduler starts with each bot session; `/checkin` must be enabled first. No real financial or document providers are registered yet. Keep bank, agent and scheduler integration in Giuseppe's scope. Finance and document tools are Python tools in Penny, not bank MCP tools.

## 1. Your scope

You own the **MCP server** and its connection to the mock bank. Eugenio should not build another MCP server: he builds the financial logic that connects to yours. Lorenzo should not build a second agent: he builds document functions that are registered in the same system.

- [ ] Maintain separate SQLite stores for the mock bank and Penny's ledger and structured knowledge.
- [x] Build a **mock bank** with a fictional balance and transactions, without real accounts.
- [x] Expose a **real MCP server** with at least three separately testable tools: `get_balance`, `get_transactions`, `get_account_info`.
- [ ] Add **CSV/JSON expense ingestion** with validation and deduplication.
- [x] Build **one Telegram bot**: a private chat authorized with `TELEGRAM_CHAT_ID`, commands and file uploads. **No dashboard or multi-user support**.
- [ ] Maintain the **initial wizard** for profile, income and Revoloot/CSV. Use separate mini-wizards for later preferences.
- [ ] Prepare the **shared harness**: instruct LLM ≤10B, system prompt, memory/context, MCP dispatcher, tool-calling loop and integration points for Finance and Documents.
- [ ] Integrate Eugenio’s and Lorenzo’s work into the single bot and agent loop.

**Outside your scope:** financial statistics, tracking and alerts (Eugenio); OCR, document classification and bill reminders (Lorenzo); full datasets and evaluation (Luca).

## 2. What to prepare first

### A. Shared data contract (essential first delivery)

- [ ] Publish `penny/core/contracts.py` with the minimum models and JSON/CSV examples.
- [ ] Agree on default category codes such as `groceries`, `housing`, `utilities`, `transport`, `leisure`, `other`.
- [ ] Use **integer cents**, `EUR`, ISO dates and stable IDs; expenses are negative and income is positive.
- [ ] Keep a **posted bank transaction** separate from **data extracted from a document**. Uploading a bill must not automatically reduce the balance.

Minimum example to share:

```json
{
  "transaction_id": "A_TX_0001",
  "account_id": "A",
  "posted_at": "2026-11-28",
  "amount_cents": -7250,
  "currency": "EUR",
  "category": "groceries",
  "description": "Supermarket",
  "source": "mock_bank",
  "external_id": "A-bank-001"
}
```

`transaction_id`/`external_id` must help identify an already imported transaction: CSV and the mock bank must not create the same expense twice.

### B. Schema and data access

- [ ] Create `penny/core/db.py` and a minimal migration/SQL schema with `accounts`, `transactions`, `categories`, `budgets`, `savings_goals`, `savings_contributions`, `documents`, `document_fields`, `notifications`, `import_batches` and `settings`.
- [ ] Define shared accessors for Eugenio and Lorenzo: read transactions and settings, save documents and record events.
- [ ] Provide a small `demo.db`, **empty or with sample data**, without depending on Luca’s final dataset.
- [ ] Keep the two simulation profiles in separate runs, without mixing results.

### C. First working MCP

- [ ] Implement `revoloot/server.py` with the three required bank tools and parameter checks (`date_from`, `date_to`, `category`).
- [ ] Test the tools directly with an MCP client before connecting the LLM: they must return real data read from the store.
- [ ] Provide a registration point in Penny for read-only financial and document tools, without implementing their logic yourself.
- [ ] Provide startup instructions: a minimal README, pinned dependencies and environment variables.

### D. Minimal Telegram and wizard

- [ ] Add `/start`, `/help`, CSV/JSON upload and an account command; check the authorized `chat_id` on the backend.
- [ ] Build a wizard with deterministic steps and buttons that collects and **saves** the initial settings; Eugenio handles later budget and savings tracking.
- [ ] Complete a demo path **without an LLM**: import → save settings → read balance.

## 3. Handoff to the others

This handoff is the critical dependency, due **by the end of December 3**. The final bot is not required yet; stable contracts and a runnable skeleton are enough.

| Recipient | Deliverables | Minimum check |
|---|---|---|
| Eugenio | `contracts.py`, read functions, mock transactions, budget/savings schema, Python tool registry | Reads three test transactions and produces an external report |
| Lorenzo | Document schema, persistence service, file handler and tool registry | Saves and reads an extracted bill without changing the balance |
| Luca | CSV/JSON schema, mock bank loader and synthetic datasets | Loads two isolated profiles and repeats the same test |

**If something is not ready:** still share the function signatures, formats and examples. The others can work with fixtures and temporary adapters.

## 4. After the handoff

- [ ] Implement and stabilize **Telegram → LLM → MCP tool choice → result → response**.
- [ ] Register Eugenio’s financial tools without rewriting their logic.
- [ ] Register Lorenzo’s document tools, forward Telegram files and show requests to confirm uncertain fields.
- [ ] Connect scheduled jobs to **one Telegram message dispatcher**; modules produce reports/events and the bot sends them.
- [ ] Protect the loop with timeouts, tool error handling, a maximum call count, invocation logs and a clear fallback for missing data.
- [ ] Check that the model **does not calculate financial values in its text**, but uses results calculated by Python/SQL tools.
- [ ] Fix integration issues without arbitrarily changing the shared contracts.

## 5. Done when

- [ ] The MCP server exposes **at least three callable tools**.
- [ ] Mock bank and CSV/JSON imports use the same transactions without duplicates.
- [ ] The initial wizard saves profile and source; later mini-wizards save user-confirmed preferences.
- [ ] A natural-language Telegram message selects the right tool and gets a consistent answer.
- [ ] The bot uses one active profile per run and data can be reset between scenarios.
- [ ] Finance and Documents integrate without another MCP server or bot.

## 6. Interfaces and communication

**Expected from the others:** Eugenio delivers self-contained calculations and jobs; Lorenzo delivers `extract_document`, lookup and reminders; Luca provides datasets and expected cases. Nobody changes `revoloot/server.py` or the main Telegram handler without coordinating with you.

**Share with the group early:** table locations, transaction format, repository structure, method signatures, command names and startup/reset steps.

**Not a priority before code freeze:** a dashboard, multi-user bot, Alpaca investments, real payments, a second LLM, Neo4j or a vector database.

## 7. Simulation integration

- [ ] Maintain configuration, simulated clock, shared services, LangGraph/MCP connections, Telegram and isolated runs.
- [ ] Agree the YAML event interface with Luca and the document review service with Lorenzo.
- [ ] Connect periodic jobs to the shared clock, including days without user events, and capture tool calls and errors when the agent is connected.
- [ ] Keep real Telegram tests separate from simulated runs.
