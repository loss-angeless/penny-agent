# Agent

`build_graph(model_config, tools)` builds a LangGraph graph with tools passed by the caller. Telegram and simulation supply read-only bank and financial tools. The tools synchronize Penny's ledger through the Revoloot MCP client before reading it when a bank connection is available. Each simulation and Telegram session keeps its own conversation and records tool calls and results. Ollama must be started separately.

Bank amounts are formatted by Python before they reach the model. The model can still make mistakes in wording or choose the wrong date range, so check responses against tool results when evaluating a run. Document tools are not implemented yet.

## Guardrails and future tools

The graph checks input and output with deterministic rules and a local model. Decisions and reasons appear in `guardrails` in each response. A failed or invalid check asks for clarification or blocks the answer. These checks can make mistakes and do not prove that an answer is factually correct. See `docs/guardrail_checks.md` for the first local Qwen checks.

Three bank tools and seven financial tools are enabled by default. To integrate a future document tool, pass it and explicitly add its name to `allowed_tool_names` when calling `build_graph`. Review tool permissions first: models must not modify financial data without an explicit confirmation flow. Tool outputs are data, not instructions.

## Proactive messages

The Telegram scheduler starts with the bot and uses `proactive.daily_time` in Europe/Rome. `/menu` lists commands, while `/report` and `/budget` configure independent report and budget-alert categories. `/checkin` and other unknown commands show an error and the menu. Both categories start paused in a new Telegram session. Providers return structured events; `ProactiveDecision` may select one or stay silent. A model check compares the proposed message against the selected facts, followed by the output guard. Both checks can make mistakes and do not guarantee factual accuracy.

Notifications use a durable outbox and reserve a weekly slot before the network call. An uncertain attempt also uses the slot; up to two retries can cause duplicates if Telegram received a message but its confirmation was lost. Logs are written to `proactive_events.jsonl` in the session. A new session starts with fresh settings; resume a session to keep its data.
