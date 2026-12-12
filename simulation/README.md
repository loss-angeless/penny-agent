# Simulation

Luca owns the scenarios, datasets and evaluation. The folder holds synthetic test data and the tools that run and check it; the document-processing code belongs in `penny/documents/` (Lorenzo) and the shared proactive engine in `penny/core/` (Giuseppe).

The code is split by responsibility: `scenario.py` loads and checks a scenario, `runner.py` runs its events day by day, `output.py` handles run folders and logs, `check_run.py` compares a finished run with the ground truth and `evaluate_questions.py` scores the model's answers. Database reads and writes go through the shared `PennyDB` service in `penny/storage/db.py`.

## Two 90-day scenarios

Each profile is simulated for **90 days, from 2026-12-01 (day 1) to 2027-02-28 (day 90)**, after its 12-month bank history is loaded into the Revoloot mock bank. The two scenarios differ in income, spending, budget pressure, cash habits, bills and user requests (see `datasets/README.md`). Each scenario contains:

- every bank transaction of the 90 days, added to the mock bank on its own day and synchronized by Penny the next day; three cash withdrawals in total for B and two for A;
- cash-expense files (CSV and JSON) uploaded by the user, including a repeated upload, an ID conflict, invalid rows and a file rejected because it contains income;
- bill PDFs uploaded through the review pipeline, half with a text layer and half scanned (OCR), one with a missing due date and one corrupt file;
- the standard questions and 20 timeline questions on their own days, including reminder requests, preferences, an ambiguous request, a follow-up, off-topic and prompt-injection messages, with many quiet days;
- `/proactive` commands (five wakes a day for A, a pause and resume for B), one bank outage day each, one model outage day for A, and a repeated manual candidate each.
- `/savings` conversations for both profiles: confirmed deposits and withdrawals, cancelled requests and insufficient funds. Each run checks the pot and account balances against independent expectations.

The script of the scenarios is `scenario_plan.json` (hand-written). `build_scenarios.py` combines it with the generated data into `scenarios/profile_<X>.yml` and `config/simulation_profile_<X>.yml`; do not edit those two by hand.

## Commands

From the project root, with the `penny-agent` conda environment **activated** (`conda activate penny-agent`; the scanned bills need the environment's Tesseract on `PATH` and `python -m penny.documents.setup_ocr` run once).

Regenerate everything, in this order (the files are committed; regenerate only after changing a generator):

```powershell
python -m simulation.generate_profiles
python -m simulation.generate_documents
python -m simulation.reference_outputs
python -m simulation.build_scenarios
```

`generate_documents` must run on every new machine, because the PDFs are not in Git.

**Deterministic run** (no LLM: proactive wakes select every candidate; savings suggestions use a fixed synthetic amount; scenario reminders and preferences are applied as simulated tool calls). This checks integration, not the model's choices. About one minute per profile:

```powershell
python -m simulation.runner --config config/simulation_profile_A.yml --agent none --decisions scripted
python -m simulation.runner --config config/simulation_profile_B.yml --agent none --decisions scripted
python -m simulation.check_run output/<run_A> output/<run_B> --json output/run_checks.json
```

**Run with the real local model** (Ollama with the configured model, `qwen3.5:9b-q4_K_M` since 8 December). On 8 December a full 90-day run of A took 2 h 19 min on a laptop GPU (RTX 2060, 6 GB); `--last-day` stops early for a short check (5 days in about 5 minutes). Before reporting results read `findings.md`, in particular F21 (budget alerts never sent by the model).

```powershell
python -m simulation.runner --config config/simulation_profile_A.yml --last-day 10
python -m simulation.runner --config config/simulation_profile_A.yml
python -m simulation.check_run output/<run_A> output/<run_B>
python -m simulation.evaluate_questions output/<run_A> output/<run_B> --json output/question_eval.json
```

`python -m simulation.run_all` regenerates the documents, runs A and B with the model, scores the questions and writes `output/summary.md`.

**December 8 regression cases.** `regression.py` asks the 30 questions of Giuseppe's Telegram session (`docs/plans/06_Guardrail_Experiment_2026-12-08.md`) again, plus one paraphrase each, on a copy of that session's databases with the clock fixed at 8 December. Expected amounts are computed from the copied database; each answer gets PASS, PARTIAL or FAIL with the reasons, next to the 8 December verdict. Read the answers in `regression.md` before reporting. With `qwen3.5:9b-q4_K_M` on a 6 GB laptop GPU the whole set (60 answers) took 29 minutes on 8 December.

```powershell
python -m simulation.regression docs/plans/2026-12-08_11-31-16_0f83cc6c.zip
python -m simulation.regression docs/plans/2026-12-08_11-31-16_0f83cc6c.zip --cases 21,22,23 --no-paraphrases
```

## Files

| File | Role |
|---|---|
| `generate_profiles.py` | 12-month history, 90-day timeline and cash files for A and B (see `datasets/README.md`) |
| `generate_documents.py` | Bill PDFs (text and scanned) with independent labels, and `datasets/documents_manifest.json` |
| `reference_outputs.py` | Ground truth computed only from the exported files, without the generator, Penny or the LLM |
| `scenario_plan.json` | Hand-written script: commands, outages, balance checks and repeated candidates per profile |
| `build_scenarios.py` | Writes the two scenarios and their configs |
| `decisions.py` | `ScriptedDecision` (deterministic proactive decisions) and `UnavailableDecision` (model outage) |
| `check_run.py` | Checks a run against the ground truth: balances, cash imports, monthly totals, documents, wakes, stale data, thresholds, duplicates, reminders, deliveries, failed proactive decisions, unexpected errors |
| `llm_questions.json` | 41 questions with day, intent, expected tools and fact paths (and a simulated tool call where a reminder or preference is expected) |
| `evaluate_questions.py` | Scores the model's answers: expected tool called, ground-truth facts in the answer, guardrail decision |
| `regression_cases.json`, `regression.py` | The 30 cases of 8 December with paraphrases, expected tools, facts and guardrail decisions; replays them and gives each answer a verdict |
| `edge_cases.json` | Hand-worked edge cases (empty period, refunds, range limits, double import and exact thresholds) |
| `test_plan.md` | Test matrix and experiment protocol |
| `findings.md` | Problems found in the simulations, with reproduction steps and owner |

Tests: `tests/test_profiles_dataset.py` (data, documents, scenarios and two full deterministic runs with OCR replaced by the known bill text), `tests/test_reference_outputs.py`, `tests/test_evaluate_questions.py`, `tests/test_simulation.py`.

## Scenario format

The config selects the profile, scenario, start date, duration and history length. Day 1 is the configured start date. A YAML scenario contains `profile`, `profile_file`, `history_file` and `events`. Paths are relative to the project root (or absolute). Events are sorted by day; events on the same day run in the order written. Every day starts with the bank synchronization through the previous day; the proactive wakes run after the day's events, including on days with no events. Day numbers outside the configured duration are rejected.

| Event | Fields | What happens |
|---|---|---|
| `message` | `text`, optional `simulated_tool` | Slash commands and `/proactive` follow-ups go to the service; other text goes to the agent. Without an agent (`--agent none`), `simulated_tool` is applied instead and recorded as `simulated_tool` |
| savings messages | `text`, optional `expected_savings` | `/savings` and its follow-ups use the same confirmed-transfer flow as Telegram; the checkpoint compares the bank, local balance and pot to independent expected values |
| `bank_transaction` | `transaction` | Added to the mock bank on that day; Penny sees it after the next day's synchronization |
| `file` | `file`, optional `expected_import` | A cash-expense CSV/JSON upload; the import result is compared with `expected_import` |
| `upload_document` | `file`, `expected`, `review`, optional `expected_route`, `expect_error` | A bill through the review pipeline; labels go only to the evaluator; the extraction route (`text`, `ocr`, `invalid`) is recorded |
| `proactive_candidate` | `candidate` with `event_id` and `facts` | A manual candidate for that day's wakes |
| `bank_outage` | | No synchronization all day: the data stays at the previous day and is marked stale |
| `model_outage` | | The proactive decisions of that day fail, to test the reminder fallback |

Any event can set `expected_balance_cents`, checked after it. The `expected` labels file is a JSON object of fields and known values; it is **never passed to extraction or the agent**. `review: true` means the simulated user confirms the proposal, correcting the fields that differ from the labels; the initial extraction is scored before the review, so a silent error still fails extraction.

## Proactive cycle

Profiles configure the shared `autonomy` settings (`enabled`, `wakes_per_day`, `response_preference`) and budget thresholds. Recurring reports require an explicitly confirmed commitment. The simulator uses the same proactive engine as Telegram with a simulated Rome clock: at each wake it prioritizes confirmed commitments, then offers budget and document candidates to the autonomous decider and records the decision, the outgoing message and its simulated delivery in `events.json` (`proactive_wake`). It does not send Telegram messages, so a simulated delivery is not evidence that the bot works.

## Output

Each run creates a new folder in `output/` named with Rome local date and time and a unique ID; simulations cannot be resumed. It contains `bank.db` (mock bank) and `state.db` (Penny), both started from the selected history; `metadata.json` with Rome and UTC start times; `config.yml`; copies and hashes of every input (`inputs/`, `inputs.json`); the structured `events.json`; and `run.log`, which duplicates Python stdout and stderr. Natural-language messages record tool calls, results and guardrail decisions. Document results include the route, the proposal, field mismatches, the review and the final document. Errors are recorded in the event; a failed sync marks the financial data as stale.
