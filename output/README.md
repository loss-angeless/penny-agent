# Simulation results

This folder contains two independent simulations of Penny. Each run covers
90 simulated days, from 1 December 2026 to 28 February 2027, using a synthetic
user profile and a mock bank.

- [Profile A](profile_A_90_days/) has a more stable income.
- [Profile B](profile_B_90_days/) has a more variable income.

Start with the analysis for [Profile A](profile_A_90_days/analysis_profile_A_90_days.md)
or [Profile B](profile_B_90_days/analysis_profile_B_90_days.md). These files
summarize the scenario, results, strengths and observed problems.

## What is inside each folder

| File or folder | Contents |
| --- | --- |
| `analysis_profile_…_90_days.md` | A written analysis of the run and its results. |
| `events.json` | The recorded events in the simulation. Message events can include Penny's replies, tool calls and guardrail decisions. |
| `run.log` | The runtime log, including recorded events and responses. |
| `bank.db` | The mock bank's SQLite database, including accounts and transactions. |
| `state.db` | Penny's SQLite database, including financial data, documents, preferences and other run state. |
| `config.yml` | The run configuration, including the model, profile, start date and duration. |
| `metadata.json` | The real start time of the run and its time zone. |
| `preferences.md` | The response preference file saved with the run. |
| `inputs.json` | An index of input files, their original paths, copies and SHA-256 hashes. |
| `inputs/` | Copies of the scenario, profile, financial history and files used during the run, such as synthetic bills and cash expenses. |

## Where to look

- **Results and limitations** — read the analysis Markdown file.
- **A specific question, answer, tool call or guardrail decision** — search
  `events.json` or `run.log` for the text or simulated date.
- **A proactive wake or simulated delivery** — search `events.json` by date
  and event type. A simulated delivery does not prove delivery through Telegram.
- **The original scenario or a synthetic document** — open `inputs/`.
  Use `inputs.json` to identify the corresponding copy.
- **The model and simulation settings** — open `config.yml`.
- **Bank or agent data** — open `bank.db` or `state.db` with an SQLite
  browser.

Some recorded paths refer to the computer and folder names used during the
original runs. The copies in `inputs/` are included here for inspection.
