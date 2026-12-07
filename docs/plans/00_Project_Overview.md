# Penny — Shared project overview

**Read this document carefully before starting your individual plan.** It describes the intended end-to-end behaviour of Penny and the responsibilities of the main components. It is a target for verification, not a claim that every path already works correctly. Check the code, tests and actual results; report and fix problems in your own area.

## What Penny is

Penny is a personal-finance assistant with a Telegram interface and a separate simulation mode. The same agent, financial calculations, database conventions and proactive cycle should serve both paths. Revoloot is a **fictional bank** exposed through an MCP server; it is not a real bank connection. Penny keeps its own relational SQLite data and does not need a graph database, embeddings or a vector database.

A user can ask about their finances, upload transactions or documents, set a budget, request a financial reminder and receive useful proactive messages. Penny should use actual data and tools for financial facts, rather than inventing amounts or performing financial arithmetic in the language model.

## From initial setup to daily data

1. In Telegram, `/start` begins a small wizard: name, employment, connection to Revoloot, and confirmation or correction of the latest recognized salary. If no salary is recognized, Penny asks for a monthly reference income. The wizard should not ask for budget categories, report preferences or proactive settings.
2. The bank's synthetic account and transaction history should become available through MCP. Penny stores its own copy of the financial data in SQLite. The expected budget history covers up to 12 months; the user must be told if the available history is shorter.
3. A deterministic job should synchronize bank transactions at **01:00 Europe/Rome**, through the end of the previous day, without calling the LLM. If the bot was offline or the bank failed, it should recover missing data on restart or a later wake. Imports and retries must not duplicate transactions, and stale data must be indicated.
4. After setup, user-uploaded **CSV or JSON transaction files represent cash expenses only**. Each expense uses an existing spending category; a payment-method column is not required. Imported cash expenses count towards spending and budget, but should not debit the bank account again.
5. A bank cash withdrawal reduces the bank balance, has no expense category and does not consume a budget. A report should list withdrawals separately from spending. For example, withdrawing EUR 200 and later importing a EUR 30 cash grocery expense should reduce the bank balance by EUR 200 and add EUR 30 to grocery spending.

The fixed spending categories are `housing`, `utilities`, `groceries`, `transport`, `health`, `subscriptions`, `leisure`, `shopping` and `other`. Cash files use the project's transaction format, including stable transaction IDs, dates, amounts in integer cents and one of these categories. The import channel identifies cash internally; the user does not need to specify a payment method.

## Commands and user interactions

| Command | Intended purpose |
|---|---|
| `/start` | Start or continue the initial setup. |
| `/balance` | Show the current bank account balance. |
| `/budget` | Propose, edit and approve monthly category budgets and alert thresholds. |
| `/income` | Update the monthly reference income without silently changing an approved budget. |
| `/proactive` | Set the daily wake count and report period, or pause and resume proactive messages. |
| `/menu` | List the available commands. |
| `/help` | Explain the available commands. |

Unknown slash commands should explain that the command is not recognized and show the menu. `/checkin`, `/report`, `/documents` and the old Italian command names are not separate commands in the intended interface. Users can also ask financial questions or request financial reminders in ordinary chat.

### Budget and report

`/budget` should use the existing fixed spending categories, the confirmed reference income, user-entered fixed expenses and up to 12 months of available transaction history. The calculation should be deterministic. Penny presents proposed monthly limits; the user may edit them and must approve them. The total must not exceed the reference income. The warning and critical thresholds default to 80% and 100% and should be editable. An approved monthly budget recurs until changed, without rewriting past months.

The report is an activity of the shared proactive cycle, rather than a separate command. Its user-selected period defaults to seven days. It should use deterministic calculations for total income, expenses net of refunds, spending by category and separately reported withdrawals. The LLM may decide whether to communicate a report opportunity; a report it explicitly declines should not be repeatedly offered for the same period.

### Document ingestion

A user may upload a bill PDF. Selectable-text PDFs should use direct text extraction; image-only scanned PDFs should use OCR. Penny should derive structured fields such as type, vendor, amount, dates, category and due date, then present a proposal for user review and confirmation before retaining the confirmed information in SQLite. Document tools should let the agent retrieve confirmed information and upcoming deadlines. Receipt ingestion is outside the current scope; cash expenses are provided through CSV/JSON.

Each confirmed bill should have a payment state separate from its document-review state: `unknown` until established, then `paid` or `unpaid` when the user explicitly supplies that information. The user should be able to ask about or correct the state in Telegram and simulation. The proactive cycle may consider eligible due dates, but must not remind the user to pay a bill recorded as paid or present an unknown state as a fact. Updating this state does not move money or change the bank balance. Lorenzo owns this payment-state integration; its actual behaviour must be tested.

Lorenzo owns document processing and its fixes. The financial and proactive work may exercise the existing interface, but should not replace or redesign his document pipeline.

## Agent, memory and proactive loop

An ordinary chat request should go through input guardrails, the LangGraph agent and its available tools, then output guardrails. Harmless off-topic messages should receive a brief, friendly redirect to personal finance; malicious instruction overrides should be blocked. Guardrails and language-model output need practical testing and can make mistakes.

The agent should use read-only bank, financial and document tools to look up facts. Controlled reminder and response-style tools may store explicit user requests. The project uses Markdown skill instructions: a short index describes available skills and detailed instructions are read when needed. Response-style preferences are stored per user; structured records, reminder state and delivery history belong in the database. A recent history of up to 15 checks supplies context without replacing durable state.

The shared scheduler should run independently of the 01:00 bank sync. A new user starts with three wakes per day, normally at 09:00, 15:00 and 21:00 Rome time; `/proactive` permits one to five wakes distributed between 09:00 and 21:00. At each wake, the system should gather eligible financial and document information, pass context and skills to the agent, and let it decide what is useful. Several selected items should be combined in one message; the agent may otherwise stay silent.

An explicit personal-finance reminder should be stored with its description and local due date or time, confirmed to the user and attempted at the first wake on or after it. If the model is unavailable, the scheduler should still attempt a simple factual reminder. Pausing the cycle pauses delivery; due reminders should be recovered when it resumes. A restart should recover missed work without replaying every missed wake. Durable delivery state, stable identities and deduplication are needed to prevent repeated processing; an uncertain Telegram network result must be recorded honestly because a retry can duplicate a message already received.

## Simulation and evidence

Simulation runs without Telegram, using fictional profiles A and B, a mock-bank clock and scenario events. A profile JSON defines the synthetic account, approved budgets and proactive preferences. Bank history is loaded into Revoloot; transaction CSV/JSON uploads in a scenario follow the cash-expense rules above. Document events pass synthetic files through the same intended review pipeline. The simulated clock advances day by day and the shared proactive engine should run at the configured times.

Scenarios can also provide manual candidates and use simulated model decisions for repeatable tests. Results should distinguish collected information, the agent decision, any outgoing message and delivery or non-delivery reason. Compare financial results with independently calculated expected values, keep the exact version/configuration/inputs/logs for each experiment, and run a separate test with the real local model. A simulation does not establish that the real Telegram connection or OCR installation works.

## Working agreement

Read your own plan after this overview, inspect the relevant code and test the intended behaviour in your area. When an older individual note or example conflicts with this overview, treat the overview as the shared target and raise the discrepancy with the team. Fix defects within your assigned scope and coordinate shared-interface changes. The team must base the report and slides on verified results, not on this target description alone.
