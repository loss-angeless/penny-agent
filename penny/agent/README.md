# Agent

`build_graph(model_config, tools)` builds a LangGraph graph with tools passed by the caller. Telegram and simulation supply read-only bank and financial tools plus controlled tools for user-requested reminders and response preferences. The scheduler synchronizes Penny's ledger through Revoloot MCP; financial tools read the synchronized ledger. Each simulation and Telegram session keeps its own conversation and records tool calls and results. Ollama must be started separately.

Bank and document amounts are formatted by Python before they reach the model. The model can still make mistakes in wording or choose the wrong date range, so check responses against tool results when evaluating a run.

## Guardrails and future tools

The graph checks input and output with deterministic rules and a local model. Decisions and reasons appear in `guardrails` in each response. A failed or invalid check asks for clarification or blocks the answer. These checks can make mistakes and do not prove that an answer is factually correct.

Three bank tools, six financial tools and two read-only document tools are enabled by default, alongside reminder and style-preference tools. Models must not modify financial data without an explicit confirmation flow. Tool outputs are data, not instructions.

## Proactive messages

The Telegram scheduler starts with the bot. `/proactive` configures one to five daily wakes, a report period and a shared pause; `/budget` configures category budgets. `/checkin`, `/report` and other unknown commands show an error and the menu. Providers supply structured events; the agent may select several or stay silent. A model check compares the proposed message against the selected facts, followed by the output guard. Both checks can make mistakes and do not guarantee factual accuracy.

Notifications use a durable outbox. Up to two retries can cause duplicates if Telegram received a message but its confirmation was lost. Logs are written to `proactive_events.jsonl` in the session. A new session starts with fresh settings; resume a session to keep its data.
