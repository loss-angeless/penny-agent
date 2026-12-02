# Penny Agent

A personal finance assistant for the LLM Lab project. The proposed data contract is in [the shared data contract](docs/plans/05_Shared_Data_Contract.md). The four personal plans and the calendar are in the same folder. The group must agree on any breaking changes to the contract.

## Current status

This is a starting point, not the finished agent. The automated simulation runs basic messages (`/balance`, `/help`), CSV/JSON imports and new transactions in an isolated database. `PennyService` is the shared entry point for the simulation and the Telegram adapter. The MCP server exposes three tools and `agent/graph.py` defines a LangGraph graph, but **the MCP client and the connection between the graph and the shared service are not implemented or tested yet**. The document pipeline, confirmations and corrections, onboarding, notification scheduler, Finance modules, full A/B datasets and end-to-end evaluation still need work. PDFs and images currently get a message saying the feature is not available. The simulation does not test extraction, MCP calls or LangGraph.

The MCP server, graph and bot need their environment packages. They still need to be tested here with an MCP client, Ollama and an authorized Telegram chat. The automated test does not test Telegram. The bot does not set up a profile and needs a database that has already been populated.

## Environment

Install Miniconda or Anaconda, then run these commands from the project root:

```powershell
conda env create -f environment.yml
conda activate penny-agent
python shared/check_examples.py
python -m unittest discover -s tests -v
```

`environment.yml` installs the Python dependencies from `requirements.txt`, our single pip dependency list. Version ranges are not a lockfile: record the installed versions when comparing results. Conda, Ollama and model weights are installed separately and are not in the repository.

To try a local model, start Ollama and download one, for example `ollama pull qwen3.5:2b`. Before the final evaluation, also try `qwen3.5:9b` if the machine has enough memory. RAM use and speed depend on quantization and context size. No model has been downloaded or tested automatically yet.

## Simulation

```powershell
python -m simulation.runner --config config/simulation.yml
```

The YAML config selects the scenario, profile, start date, duration in days and history length in months. Events must fall in [start date, start date + duration); events outside that range are rejected. History is filtered to the selected number of months, and earlier transactions are included in the opening balance. The example uses only the group's six sample transactions: it is not the 12-month dataset Luca will prepare.

The scenario is a separate YAML file with user actions and external events by simulated day. The runner processes daily ticks even on days without events and preserves the written order of events on the same day. See [the simulation guide](simulation/README.md) for the format, label files, review behavior and outputs. Older JSON scenarios using dates are still accepted.

Each run creates a separate folder in `output/` with its config, input copies and hashes, event records, a working database and SQLite snapshots. The selected model is recorded in the config, but the model is not run by the current service. Daily scheduler ticks and document uploads report that those integrations are unavailable; they do not simulate successful extraction or scheduled jobs. Tool calls can only be recorded once a connected service provides them. The real Telegram bot needs a separate test. `output/` and `data/` are excluded from Git.

## Telegram and MCP

The bot is in `telegram_bot/bot.py`. It needs `mode: normal`, an existing database, and `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` environment variables. It only accepts the authorized private chat. Start it with `python -m telegram_bot.bot --config config/normal.yml`. No real Telegram test has been run yet; avoid real data until onboarding and integrations are complete and tested.

Start the MCP server with `python -m mcp_server.server` after explicitly setting `PENNY_DB_PATH`. Use an MCP client for the stdio transport. Do not write logs to the server's stdout.

## Folders

`core/` holds shared contracts and services, `bank/` handles ingestion and the mock bank, `agent/` holds the graph, `mcp_server/` holds the server, and `telegram_bot/` holds the interface. `finance/` is Eugenio's area, `documents/` is Lorenzo's, and `simulation/` is Luca's. `shared/` holds the common schema, category list and fixtures, not experiment output. `docs/` holds plans and documentation.
