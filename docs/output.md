# Session and simulation output

Each run gets its own folder under `output/`. The folder name uses Rome time
and includes a short ID. Telegram sessions can be resumed; simulations always
start a new run. These folders can contain private financial information.

## Telegram sessions

- `state.db`: Penny's profile, transactions, documents and check-in settings.
- `bank.db`: the Revoloot mock bank. It exists only for Revoloot sessions.
- `metadata.json`: session identity and start time, checked when resuming.
- `wizard.json`: onboarding progress and selected data source.
- `uploads/`: original files received on Telegram. Keep it when resuming.
- `bank_sync.json`: last successful Revoloot sync date, used in stale-data warnings.
- `conversation.json`: conversation memory used when the session is resumed.
- `agent_events.jsonl`: diagnostic trace of questions, answers, model settings,
  tool calls, guardrails and errors. It repeats some conversation text, but it
  is not the memory used by Penny. Keep it to review agent behaviour; it is
  not required to resume the conversation.
- `proactive_events.jsonl`: diagnostic trace of the scheduler and its checks.
- `run.log`: terminal output for all starts of this session.

The diagnostic logs are useful for debugging and evaluation but are not
needed to resume a session. Files are created when the corresponding feature
is used; an empty `uploads/` folder is normal.

## Simulations

- `state.db` and `bank.db`: isolated Penny and Revoloot databases.
- `config.yml` and `metadata.json`: effective configuration and run identity.
- `inputs/` and `inputs.json`: copies of input files and their SHA-256 hashes.
- `events.json`: simulated events, responses, tool traces and checks.
- `run.log`: terminal output for the run.

Simulation output is useful for comparing runs and investigating failures.
It is not used to resume a Telegram session.
