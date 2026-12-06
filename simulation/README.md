# Simulation

Luca owns the scenarios, datasets and evaluation. Lorenzo and Luca can both use the documents and labels under `simulation/documents/` (ignored by Git and shared separately). The folder holds synthetic test data; the document-processing code belongs in `penny/documents/`.

The code is split by responsibility: `scenario.py` loads and checks the scenario, `runner.py` runs its events, and `output.py` handles run folders and logs. Database reads and writes go through the shared `PennyDB` service in `penny/core/db.py`.

## Profiles A/B: data, ground truth and scenarios

**Quick way:** with Ollama running, `python -m simulation.run_all` generates the documents, runs A and B, scores the questions and prints a short summary (also saved as `output/summary.md`). `python -m simulation.run_all --runs output/<run_A> output/<run_B>` only summarises existing runs.

Regenerate everything from the project root, in this order:

```powershell
python -m simulation.generate_profiles
python -m simulation.reference_outputs
python -m simulation.generate_documents
python -m simulation.build_scenarios
python -m simulation.runner --config config/simulation_profile_A.yml
python -m simulation.runner --config config/simulation_profile_B.yml
python -m simulation.evaluate_questions output/<run_A> output/<run_B> --json output/question_eval.json
```

The runs need Ollama with the configured model (`qwen3.5:2b`); without it the balance checks still run, but every standard question fails.

| File | Role |
|---|---|
| `generate_profiles.py` | Reproducible 12-month A/B dataset and demo events (see `datasets/README.md`) |
| `reference_outputs.py` | Expected results computed only from the exported files, without the generator or the LLM |
| `generate_documents.py` | 7 synthetic documents from the ledger (bills, a receipt, an invoice, a scanned image) and their labels in `documents/`; the committed list is `datasets/documents_manifest.json`. The image needs PyMuPDF |
| `build_scenarios.py` | Writes `scenarios/profile_<X>.yml` and `config/simulation_profile_<X>.yml` with balances, documents and check-in candidates taken from the ground truth |
| `edge_cases.json` | Hand-worked edge cases (empty period, refunds, range limits, double import, exact thresholds, savings) |
| `llm_questions.json` | 23 standard questions with intent, expected tools and fact paths (including document questions, refusals and false-block checks) |
| `test_plan.md` | Test matrix, LLM evaluation criteria and experiment protocol |
| `findings.md` | Bugs and limits found in the simulations, with reproduction steps and responsible module |
| `evaluate_questions.py` | Scores the standard questions of finished runs: expected tool called and ground-truth facts found in the answer (an automatic first pass: read the answers before reporting) |

Each profile scenario loads the full history on 2026-12-01, checks `/balance`, enables the check-in with a weekly limit of 1 and sends the standard questions; it uploads the profile's documents on day 3 and asks the document questions on day 4; it injects the demo transactions on their own day with the expected balance, adds synthetic check-in candidates (two on the same day, the weekly limit, a new week, a repeated event) and checks `/balance` again on day 10. The documents must be generated before a run. Tests: `tests/test_profiles_dataset.py`, `tests/test_reference_outputs.py` and `tests/test_evaluate_questions.py`.

## Run

```powershell
python -m penny --config config/simulation.yml
```

The config selects the profile, scenario, start date, duration and history length. Day 1 is the configured start date. A separate YAML scenario contains `profile`, `profile_file`, `history_file` and `events`. Paths are relative to the project root (or absolute). Events are sorted by day; events on the same day run in the order written. The daily scheduler hook runs before that day's events, including on days with no events.

```yaml
profile: A
profile_file: simulation/datasets/profile_A_config.json
history_file: simulation/datasets/profile_A.json
events:
  - day: 7
    type: upload_document
    file: simulation/documents/gas_bill.pdf
    expected: simulation/documents/gas_bill.labels.json
    review: true
  - day: 15
    type: message
    text: How much was my last gas bill?
```

The paths above illustrate the format; the real document events are generated from `datasets/documents_manifest.json` (see "Profiles A/B" above). The `expected` file is a JSON object of canonical fields and known values, for example `{"amount_cents": 9600, "vendor": "Gas Demo"}`. It is read by the evaluator and **never passed to extraction or the agent as OCR output**. `review: true` means the simulated user checks the result and confirms or corrects it; omit it or set it to `false` for no user review. A review is sent through the shared confirmation service. The initial extraction is always scored before corrections, so a silent error still fails extraction even if the user later fixes it.

Supported events: `message` (`text`), `file` (`file` or `path`, for CSV/JSON), `upload_document` (`file`, `expected`, optional `review`), `bank_transaction` (`transaction`, using the shared contract), and `checkin_candidate` (`candidate` with `event_id` and `facts`). An event can set `expected_balance_cents`. Older JSON scenarios with `date` are accepted as YAML. Day numbers outside the configured duration are rejected. The default scenario uses Luca’s profile A and its 12-month history.

## Synthetic check-in

The check-in is disabled until configured. The same `/checkin` menu works in Telegram and simulation: choose `enable`, enter a positive weekly limit, and use `/checkin` again to change it or pause. Settings and counters are stored in the session database. Telegram uses a daily scheduler while the bot is running; its production event registry is still empty.

For a synthetic scenario, configure it through messages and add a candidate:

```yaml
events:
  - {day: 1, type: message, text: /checkin}
  - {day: 1, type: message, text: enable}
  - {day: 1, type: message, text: '2'}
  - day: 2
    type: checkin_candidate
    candidate:
      source: finance
      event_id: synthetic-check-1
      facts: {description: 'A synthetic test event'}
```

The simulator passes all eligible candidates for a day to the same decision interface used by the Telegram scheduler; the model can select one or stay silent. A candidate has `source`, `event_id`, and `facts`; legacy scenarios without `source` remain supported. If the check-in is enabled but there is no candidate, it records `no_candidate` without calling the model. The model may decide to stay silent. A deterministic check enforces the per-account weekly limit and prevents a recorded event from being sent twice. Weeks begin on Monday in simulated time. Results appear in `events.json`; no Telegram message is sent. Eugenio and Lorenzo can later supply structured facts and real checks through this interface. Normal mode has a daily scheduler, but no real financial or document providers are connected yet.

Each run creates a new output folder; simulations cannot be resumed. Each run gets an output folder with `bank.db` for the mock bank and `state.db` for Penny. Both start with the selected history; Penny then synchronizes daily through MCP stdio. A bank transaction event is added to the bank first, followed by another synchronization. The bank clock prevents future transactions from appearing early.

The folder is named with Rome local date and time and a unique ID. It contains `metadata.json` with Rome and UTC start times, the config, copies and hashes of inputs, structured `events.json`, and `run.log`. Each daily tick, bank synchronization and user event is recorded. Natural-language messages use LangGraph and record tool calls and results. Document results include the proposal, field mismatches, review response and final document when available. Event errors are recorded and the run continues; an error during the daily bank synchronization stops the run. `run.log` duplicates Python stdout and stderr to the log and terminal during the run, including caught errors and tracebacks. It does not capture output that bypasses Python streams, such as a subprocess writing directly to the terminal. Errors before the output folder is created appear only in the terminal.

The default document pipeline and financial monitoring jobs are not connected. Document uploads are recorded as unavailable and the existing daily service hook as `scheduler_unavailable`; this is not an OCR or real financial monitoring test. See `penny/documents/README.md` for the integration interface. Telegram is not called by a simulation; test the real bot separately with synthetic data.
