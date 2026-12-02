# Simulation

Luca owns the scenarios, datasets and evaluation. Lorenzo and Luca can both use the documents and labels under `simulation/datasets/`. The folder holds synthetic test data; the document-processing code belongs in `documents/`.

## Profiles A/B: data, ground truth and scenarios

Regenerate everything from the project root, in this order:

```powershell
python -m simulation.generate_profiles
python -m simulation.reference_outputs
python -m simulation.build_scenarios
python -m simulation.runner --config config/simulation_profile_A.yml
python -m simulation.runner --config config/simulation_profile_B.yml
```

| File | Role |
|---|---|
| `generate_profiles.py` | Reproducible 12-month A/B dataset and demo events (see `datasets/README.md`) |
| `reference_outputs.py` | Expected results computed only from the exported files, without the generator or the LLM |
| `build_scenarios.py` | Writes `scenarios/profile_<X>.yml` and `config/simulation_profile_<X>.yml` with balances taken from the ground truth |
| `edge_cases.json` | Hand-worked edge cases (empty period, refunds, range limits, double import, exact thresholds, savings) |
| `llm_questions.json` | 15 standard questions with intent, expected tools and fact paths |
| `test_plan.md` | Test matrix, LLM evaluation criteria and experiment protocol |

Each profile scenario loads the full history on 2026-12-01, checks `/balance`, sends the standard questions, injects the demo transactions on their own day with the expected balance, and checks `/balance` again on day 10. Tests: `tests/test_profiles_dataset.py` and `tests/test_reference_outputs.py`.

## Run

```powershell
python -m simulation.runner --config config/simulation.yml
```

The config selects the profile, scenario, start date, duration and history length. Day 1 is the configured start date. A separate YAML scenario contains `profile`, `profile_file`, `history_file` and `events`. Paths are relative to the project root (or absolute). Events are sorted by day; events on the same day run in the order written. The daily scheduler hook runs before that day's events, including on days with no events.

```yaml
profile: A
profile_file: shared/sample_profile.json
history_file: shared/sample_transactions.json
events:
  - day: 7
    type: upload_document
    file: simulation/datasets/profile_a/gas_bill.pdf
    expected: simulation/datasets/profile_a/gas_bill.labels.json
    review: true
  - day: 15
    type: message
    text: How much was my last gas bill?
```

The paths above illustrate the format; Luca and Lorenzo still need to add their documents. The `expected` file is a JSON object of canonical fields and known values, for example `{"amount_cents": 9600, "vendor": "Gas Demo"}`. It is read by the evaluator and **never passed to extraction or the agent as OCR output**. `review: true` means the simulated user checks the result and confirms or corrects it; omit it or set it to `false` for no user review. A review is sent through the shared confirmation service. The initial extraction is always scored before corrections, so a silent error still fails extraction even if the user later fixes it.

Supported events: `message` (`text`), `file` (`file` or `path`, for CSV/JSON), `upload_document` (`file`, `expected`, optional `review`) and `bank_transaction` (`transaction`, using the shared contract). An event can set `expected_balance_cents`. Older JSON scenarios with `date` are accepted as YAML. Day numbers outside the configured duration are rejected. The default example is a small balance check, not a 12-month dataset or a complete scenario.

Each run gets its own database and output folder containing config, copies and hashes of scenario, data and documents, `events.json`, `run.log`, and database snapshots. Each daily tick and event is recorded. Document results include the proposal, field mismatches, review response and final document when available. Event errors are recorded and the run continues. The runner captures tool calls only if the connected service includes them in its response; MCP and LangGraph are not connected yet. It does not record private model reasoning or the entire terminal.

The default document pipeline and scheduler are not connected. Document uploads are recorded as unavailable and daily ticks as `scheduler_unavailable`; this is not an OCR or scheduler test. See `documents/README.md` for the integration interface. Telegram is not called by a simulation; test the real bot separately with synthetic data.
