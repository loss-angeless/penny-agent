# Agent

`build_graph(model_config, tools)` builds a LangGraph graph with tools passed by the caller. Telegram and simulation send natural-language messages through the graph and supply read-only bank tools. The tools synchronize Penny's ledger through the Revoloot MCP client before reading it. Each simulation and Telegram session keeps its own conversation and records tool calls and results. Ollama must be started separately.

Bank amounts are formatted by Python before they reach the model. The model can still make mistakes in wording or choose the wrong date range, so check responses against tool results when evaluating a run. Finance and document tools are not implemented yet; they can be supplied through the same `tools` argument.
