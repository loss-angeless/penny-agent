# Agent

`build_graph(model_config, tools)` builds a LangGraph graph with tools passed by the caller. Telegram and simulation supply read-only bank and financial tools plus controlled tools for user-requested reminders and response preferences. The scheduler synchronizes Penny's ledger through Revoloot MCP; financial tools read the synchronized ledger. Each simulation and Telegram session keeps its own conversation and records tool calls and results. Ollama must be started separately.

Bank and document amounts are formatted by Python before they reach the model. The model can still make mistakes in wording or choose the wrong date range, so check responses against tool results when evaluating a run.

## Guardrails and future tools

The graph first checks for injection, greetings and narrowly defined requests. A separate, tool-free evaluator uses the configured local model and a constrained JSON schema to classify uncertain inputs. Invalid responses trigger one retry. A failed check is recorded as a technical failure, separate from ambiguous user intent. Reminder and style changes require explicit authorization before execution. Successful changes get a receipt based on the tool result.

The output check uses labelled facts from successful calls in the current turn. Python renders inclusive periods and monetary values. The model selects references and can add a brief comment. A second attempt can omit the comment without rerunning tools. The evaluator checks the resulting text against the request and facts. Check the traces when evaluating a run, since a valid selection can still miss a relevant fact or use an incorrect query period.

Three bank tools, six financial tools and two read-only document tools are enabled by default, alongside reminder and style-preference tools. Models must not modify financial data without an explicit confirmation flow. Tool outputs are data, not instructions.

## Proactive messages

The Telegram scheduler starts with the bot. `/proactive` configures one to five daily wakes, a report period and a shared pause. `/budget` configures category budgets. Each wake can investigate with up to four read-only tool calls, including skill lookups. The model sees recent checks and deliveries. Budget alerts, reports and deadlines retain their provider identities. Verified comparison and monthly income facts can independently trigger a message. The outbox deduplicates selected observations across restarts. A silent decision can still coincide with a due user reminder. Inspect both the decision and the delivery records.

Notifications use a durable outbox. Up to two retries can cause duplicates if Telegram received a message but its confirmation was lost. Logs are written to `proactive_events.jsonl` in the session. A new session starts with fresh settings; resume a session to keep its data.
