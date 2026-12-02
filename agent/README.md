# Agent

`build_graph(model_config, tools)` builds a LangGraph graph with tools passed by the caller. The MCP client and the connection to the shared service still need to be built; Telegram and the simulation do not use the graph yet. Ollama must be started separately.
