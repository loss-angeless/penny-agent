# Penny Agent

Penny is a personal finance assistant. The agent, application services and Telegram adapter are in `penny/`. `mock_bank/` provides a separate simulated bank and MCP server; `simulation/` contains Luca’s test scenarios and datasets. `penny/resources/` holds the shared SQLite schema and categories. `docs/` contains the team plans and data contract.

## Setup

Create a Conda environment with Python 3.11 or newer, activate it, and install the project:

```powershell
conda create -n penny-agent python=3.11
conda activate penny-agent
python -m pip install -e .
```

Install and run Ollama separately and download the model selected in the YAML. The LangGraph conversation is not connected yet.

## Simulation

```powershell
python -m penny --config config/simulation.yml
```

The default uses Luca’s profile A and 12 months of synthetic history. Change profile, start date, duration and history in the YAML; use `config/simulation_profile_B.yml` for profile B. Each run creates a new folder in `output/`, with separate `bank.db` and `state.db`, input copies, events and `run.log`. Simulations cannot be resumed. See [the simulation guide](simulation/README.md).

Luca and Lorenzo share synthetic PDFs, images and labels separately in `simulation/documents/`; that folder is ignored by Git. Document extraction and the scheduler are not connected yet.

## Telegram sessions

Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` as environment variables and run:

```powershell
python -m penny --config config/normal.yml
```

With `session.resume: null`, each start creates a fresh session in `output/`, with an empty `state.db`, `uploads/`, metadata and `run.log`. No synthetic profile is loaded. The profile setup wizard is not implemented, so balance and transaction import report that setup is required.

To resume a Telegram session, set `session.resume` in `config/normal.yml` to the session folder name inside `output/`, or its absolute path inside `output/`. The same database and uploaded files are reused and logs are appended. Invalid paths or a different account produce an error. Existing files in `data/` are not moved or deleted. Telegram integration needs a separate real-bot test.

## Mock bank

The bank and Penny use separate databases and communicate over local MCP stdio. For a standalone synthetic bank:

```powershell
python -m mock_bank.bootstrap --database output/bank_B.db --profile simulation/datasets/profile_B_config.json --history simulation/datasets/profile_B.csv --as-of 2026-12-01
```

The command refuses to overwrite a database. Set `PENNY_BANK_DB_PATH` and start `python -m mock_bank.server` from an MCP client. The normal-mode import wizard and full agent are still to be implemented.

Run checks with `python -m unittest discover -s tests`.
