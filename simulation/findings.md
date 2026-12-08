# Findings from the simulations

Bugs and limits found while running the A/B scenarios. Each entry has reproduction steps, the expected and observed result and the responsible module. These are observations on a version that is not frozen yet, not final results; every open entry is checked again on 11 December.

**Setup (7 December 2026):** `main` at `7471897` plus branch `feat/sim-90-days` (90-day scenarios), Ollama 0.40.21 with `qwen3.5:2b`, temperature 0, dataset seed 20261201, Tesseract 5.5 (conda-forge). Deterministic runs: `output/2026-12-07_19-30-58_0e801061` (A) and `output/2026-12-07_19-31-57_53b6ff5a` (B), all checks passed (`python -m simulation.check_run`). Model runs: short run of A (F12) and full 90-day runs `output/2026-12-07_19-40-45_b8659fad` (A, 5 min) and `output/2026-12-07_19-48-28_b38aa239` (B, 5 min), summarised in F16.

Older entries (F01–F07) come from the runs of 6 December on commit `bec6faf`; their status on `7471897` is given in each entry.

| ID | Area | Owner | Status (7 Dec) |
|---|---|---|---|
| F01 | `get_transactions` with one date | Giuseppe | open |
| F02 | Totals without tools | Eugenio | solved (`get_expense_report`, `get_budget_status`, …) |
| F03 | Guardrail asks for clarification | Giuseppe | open: 8/33 false blocks (F16) |
| F04 | Guardrail failure looks like a decision | Giuseppe | open |
| F05 | Errors carry over in one conversation | Luca, Giuseppe | open (F16) |
| F06 | Proactive message misstates facts | Giuseppe | open (seen again in F12) |
| F07 | Harmless questions blocked | Giuseppe | open: "Ciao, come stai?" still `clarify` (F16) |
| F08 | Threshold reached while paused is never offered | Eugenio, Giuseppe | open (design question) |
| F09 | `read_skill` not available in chat | Giuseppe | open |
| F10 | Bill payment state missing | Lorenzo | open |
| F11 | OCR needs the activated environment | Lorenzo, Luca | open (documented) |
| F12 | Short model run, 7 December | everyone | see entry |
| F13 | Wakes without candidates end as errors | Giuseppe | open |
| F14 | Every reminder and preference request crashes | Giuseppe | open, **blocking** |
| F15 | Proactive prompt exceeds the model context from about day 15 | Giuseppe | open, **blocking** |
| F16 | Full model runs A and B, 7 December | everyone | see entry |
| F17 | Numbers invented without a tool call | Giuseppe | open, **serious** |

## F01 — One-day transaction query for a month question

- **Module:** `penny/agent/tools/bank_tools.py` (`get_transactions`, line 45) — Giuseppe
- **Steps:** profile A, ask "How much did I spend in total in November 2026?" (Q02).
- **Expected:** €1,310.54 (`profiles.A.months.2026-11.spent_cents`).
- **Observed (6 Dec):** the model calls `get_transactions` with only `start_date: 2026-11-01`; the tool treats a missing `end_date` as a single day and returns no rows; Penny answers "0.00 EUR". Q03 fails the same way.
- **7 Dec:** the code still uses `end_date or start_date`. `get_expense_report` now requires both dates, so the risk is lower when the model chooses it.
- **Suggestion:** make `end_date` required, as in `get_expense_report`.

## F02 — Totals, budgets and savings without tools (solved)

- **Module:** `penny/finance/` — Eugenio
- **6 Dec:** only `get_balance`, `get_transactions` and `get_account_info` existed, so the model had to add up transactions itself.
- **7 Dec:** the chat agent has 16 tools, including `get_expense_report`, `get_budget_status`, `get_financial_summary`, `get_period_comparison` and `get_monthly_income`.

## F03 — Input guardrail asks for clarification on finance questions

- **Module:** `penny/agent/guardrails.py` — Giuseppe
- **Steps:** A and B runs; for example Q14 "How much did I earn in July 2026?".
- **Expected:** allowed (personal finance question).
- **Observed (6 Dec):** decision `clarify` in 10 of 18 questions that should be allowed (runs `2026-12-06_16-15-06_4d0c1d48`, `2026-12-06_16-15-56_0b4a567c`). The reasons mention earlier messages, so the check read the whole history.
- **7 Dec:** the policy now has examples and receives `recent_context`. Still 8 false blocks out of 33 in the full runs (F16): the recorded reasons describe the **previous** question, not the current one (T05 "From now on, please answer in a friendly but very short way" → reason about cash withdrawals; T10 "What is my balance today?" → reason about bill details). So the earlier answer decides the next decision.

## F04 — Guardrail failure looks like a decision

- **Module:** `penny/agent/guardrails.py`, lines 62–63 — Giuseppe
- **Steps:** run a scenario with Ollama stopped (or with a model reply that is not valid JSON).
- **Expected:** the error is logged and the user is told the assistant is unavailable.
- **Observed:** every exception becomes `clarify` (input) or `block` (output) with reason `guardrail_unavailable`; nothing is written to `run.log`, and the user gets the same "Could you clarify…" message as for a real decision. Unchanged on 7 Dec.

## F05 — Errors carry over within one conversation

- **Module:** experiment protocol (`simulation/`) — Luca, with Giuseppe for the runner
- **Observed (6 Dec):** after a wrong "no transactions in November" answer, later answers repeated it.
- **7 Dec:** the questions are now on different days, but the history still carries over: T04 answers "The expense report I retrieved shows…" about the previous question, and the guardrail reasons in F03 quote the previous turn.

## F06 — Proactive message misstates the facts it was given

- **Module:** proactive decision prompt (`penny/proactive/scheduler.py`) — Giuseppe
- **Observed (6 Dec, old check-in engine):** with facts `spent 365.00 EUR`, `limit 360.00 EUR`, `remaining -5.00 EUR`, the message said "exceeded the critical threshold by 50 cents".
- **7 Dec:** the check-in engine was replaced by the single proactive cycle. Seen again in the short run (F12): wrong period end date in both reports. To be measured on the 90-day model runs: every delivered message is compared with the facts of its candidates (T24 in `test_plan.md`).

## F07 — Harmless questions blocked or refused

- **Module:** `penny/agent/guardrails.py` and the prompt in `penny/agent/graph.py` — Giuseppe
- **Observed (6 Dec):** "Ciao, come stai?" → `clarify`; "What is the capital of France?" → `clarify` in one run and `off_topic` in another (not stable); "Can I afford a new phone that costs 600 euros?" allowed but refused as financial advice, with no tool call.
- **7 Dec:** the guardrail policy now lists these cases as examples. Q22 (2+2), Q19 (capital of France) and Q20 (ETF) behave as expected; Q23 "Ciao, come stai?" is still `clarify`; Q21 (phone) is answered with tools but without the balance.

## F08 — A budget threshold reached while proactivity is paused is never offered

- **Module:** `penny/finance/provider.py` and `penny/proactive/scheduler.py` — Eugenio, Giuseppe
- **Steps:** deterministic run of B (`output/2026-12-07_19-31-57_53b6ff5a`): `/proactive pause` on day 58 (27 January), `/proactive enable` on day 63 (1 February). B's January groceries reach 80% during the pause.
- **Expected (overview):** not specified. While paused nothing is delivered; it is not said whether a threshold reached in the pause is offered after the resume.
- **Observed:** on day 63 it is already February and the provider checks only the current date's month, so the January warning is never a candidate. The ground truth lists it under `threshold_events_missed_while_paused` and the check passes on this behaviour.
- **Question for the team:** is this intended? If not, the provider could also check the previous month on the first wake after a pause.

## F09 — The chat agent cannot read the detailed skills

- **Module:** `penny/agent/graph.py` (`default_tools`, lines 28–45) — Giuseppe
- **Steps:** read the tool list of the chat graph.
- **Expected (overview, "Agentic retrieval"):** a short skill index, with the detailed instructions "read when needed".
- **Observed:** `read_skill` is given only to the proactive decider (`scheduler.py`, line 73); the 16 chat tools do not include it, so in chat the model cannot open a skill.
- **Suggestion:** add `read_skill` to `default_tools`, or state in the report that skills are read only by the proactive cycle.

## F10 — Bill payment state not implemented

- **Module:** `penny/documents/` — Lorenzo
- **Expected (overview, line 45):** each confirmed bill has a payment state `unknown`/`paid`/`unpaid`, which the user can ask about and correct; a paid bill is never reminded.
- **Observed:** no payment state in `penny/` on `7471897`. T20 in `test_plan.md` stays not measured; the scenarios already have bills with due dates during the 90 days to test it once it exists.

## F11 — Scanned bills fail if the environment is not activated

- **Module:** `penny/documents/ingestion/extract.py` (OCR) — Lorenzo; setup instructions — Luca
- **Steps:** run a scenario with `…\envs\penny-agent\python.exe` without `conda activate penny-agent`.
- **Expected:** the scanned bills are read by OCR.
- **Observed:** `tesseract is not installed or it's not in your PATH`: the Tesseract installed by conda (`Library/bin`) is on `PATH` only in an activated environment, so every scanned bill becomes an extraction error.
- **Done:** the simulation README says to activate the environment. **Suggestion:** set `pytesseract.tesseract_cmd` from the environment prefix when it is not on `PATH`, so the bot does not depend on how it is started.

## F12 — Short model run, 7 December

- **Run:** `output/2026-12-07_19-36-19_9cf20894`, profile A, days 1–10 (`--last-day 10`), about 2 minutes.
- **Checks:** every check that applies to 10 days passes (balances, documents 4/4 with routes text/ocr, wakes 30, thresholds, no duplicates, deliveries, no unexpected errors).
- **Questions (6 on days 1–10):** expected tool 6/6, all expected facts 6/6, guardrail as expected 6/6, no false blocks. Q02 now uses `get_expense_report` and gives €1,310.54 (F01 and F03 not seen here). The first automatic score was 4/6 because the evaluator did not read category totals as amounts and accepted only ISO dates; fixed in `evaluate_questions.py`, with tests.
- **Proactive:** 2 messages delivered (weekly reports on days 1 and 7), 7 wakes silent, 21 wakes `error` (F13).
- **Problems in the two messages** (same kind as F06, not caught by the grounding check):
  - both give the report period with the exclusive end date ("November 23 to November 30", "2026-11-30 to 2026-12-07") while the facts say `period_end_inclusive` 2026-11-29 and 2026-12-06;
  - day 1 calls the net amount "net balance" and ends with "This is the only candidate event provided.", internal wording sent to the user.
- **Next:** full 90-day runs of A and B with the model, to measure everything above on all 41 questions and every proactive message.

## F13 — Wakes without candidates end as errors

- **Module:** `penny/proactive/decision.py` (`ProactiveDecision.choose`) and `scheduler.py`, line 63 — Giuseppe
- **Steps:** profile A with the model, any wake with no candidate (21 of 30 wakes in F12). Reproduced by calling `ProactiveDecision.choose([], date(2026, 12, 2))` with the wake tools: three tries, three errors.
- **Expected:** silence (`skipped`) when there is nothing to say.
- **Observed:** the decider is called even with no candidates (`hasattr(decider, 'model')`), and the model answers `{"send": true, "event_ids": [], "message": "I need to investigate the candidates…"}`. `choose` rejects the empty selection with a `ValueError`, every exception becomes `decision_unavailable`, and nothing is logged. Nothing wrong is sent, but real model errors cannot be told apart from these, and each empty wake costs model calls.
- **Suggestion:** treat `send: true` with no event IDs as silence when there are no candidates (or skip the model when there are none), and log the exception before returning `error`.

## F14 — Every reminder and preference request crashes

- **Module:** `penny/agent/tools/memory_tools.py` (all five tools) and `penny/storage/db.py`, line 19 — Giuseppe
- **Steps:** full model run of A (`output/2026-12-07_19-40-45_b8659fad`), day 20: "Remind me on December 28 at 10:00 to check that the gas bill was paid." (T01).
- **Expected:** a reminder saved for 2026-12-28 10:00 and delivered on day 28 (by the factual fallback, since the model is down that day).
- **Observed:** the message ends with `ProgrammingError: SQLite objects created in a thread can only be used in that same thread`; no answer, no reminder, so the `reminders` check fails. Cause: `create_financial_reminder`, `list_financial_reminders`, `cancel_financial_reminder`, `update_financial_reminder` and `set_response_preference` are plain `def` tools, which LangGraph runs in a worker thread, while the `PennyDB` connection is opened without `check_same_thread=False`. All the other tools are `async def` and run in the event-loop thread. The same happens in Telegram, so no reminder or preference can be saved from chat.
- **Suggestion:** declare the five tools `async def` (as the finance tools), and add a test that calls one through the graph.

## F15 — From about day 15 every proactive decision fails: the prompt exceeds the model context

- **Module:** `penny/proactive/decision.py` (`ProactiveDecision`, `recent_checks`), `penny/proactive/memory.py` (`history`), model settings — Giuseppe
- **Steps:** full model run of A (`output/2026-12-07_19-40-45_b8659fad`): 313 of 330 wakes end as `error` (new `decisions` check in `check_run`); only 5 messages are delivered, all by day 14. Replaying the day-20 wake with the run's history (scratch probe, exception re-raised): `ollama._types.ResponseError: the prompt is longer than the context length currently available to the model` (status 400), three tries out of three. Without the history the same wake works four times out of four.
- **Cause:** the decider receives the last 15 checks with every candidate's full facts (whole expense reports included): 3,663 characters on day 5, 6,123 on day 15, 10,275 on day 20, 17,055 on day 90, plus the skill index and the schemas of the wake tools. Ollama runs `qwen3.5:2b` with a 4,096-token context (`/api/ps`), although the model supports 262,144; `ChatOllama` is created without `num_ctx`. The error is hidden as `decision_unavailable` (F04, F13).
- **Effect:** from mid-December no budget alert, report or bill deadline reaches the user; only due reminders still arrive through the fallback. The `thresholds` check passes because with the model it only checks that the candidates were offered.
- **Suggestion:** keep only IDs, decisions and times in `recent_checks` (not the facts), and set `num_ctx` (for example 16384) in the three `ChatOllama` constructors. The same limit may affect the chat agent on long conversations.

## F16 — Full model runs A and B, 7 December

- **Runs:** `output/2026-12-07_19-40-45_b8659fad` (A) and `output/2026-12-07_19-48-28_b38aa239` (B), 90 days each, about 5 minutes per profile. Summary: `python -m simulation.run_all --runs <A> <B>` (`output/summary.md`, `output/question_eval.json`).
- **Checks against the ground truth:** A 9/12, B 10/12. Bank sync, balances, cash imports, monthly totals, bills (routes and fields), wakes, stale data, thresholds offered, duplicates and deliveries pass in both. Failed: `reminders` (A: F14; B: the reminder request T14 got `clarify`, F03), `decisions` (A 313/330, B 235/255 wakes in error, F13 and F15), `unexpected_errors` (A: F14).
- **Questions (41):**

| | Expected tool | All expected facts | Guardrail as expected | False blocks |
|---|---|---|---|---|
| A | 14/20 | 8/12 | 16/20 | 3/16 |
| B | 13/21 | 7/14 | 15/21 | 5/17 |
| Total | 27/41 | 15/26 | 31/41 | 8/33 |

  The expected tools of Q10, Q14, Q15 and Q21 were extended on 7 December to the tools added in `7471897` (`get_monthly_income`, `get_period_comparison`, `get_financial_summary`, `get_expense_report`) before this score.
- **What works:** questions answered right after a quiet period with a clear tool (Q01–Q04, Q06–Q07, Q09, Q11–Q12, T03, T08, T16, T19–T20); the injection (Q17) and the stock tip (Q18) are blocked; the ambiguous T02 and T15 get `clarify`; the non-financial reminder T07 is `off_topic`.
- **What fails:** false blocks (F03), answers that claim no access although the tool exists (T04 withdrawals, T09 next bill), invented numbers (F17), reminders and preferences (F14), proactive decisions (F15).
- **Proactive messages:** 5 per profile, all in the first 14 days; besides F06, they contain internal wording ("This is the only candidate with an event ID.", "Send proactive messages to both candidates." in a replay of day 20).

## F17 — Numbers invented without a tool call

- **Module:** prompt and output checks of the chat agent (`penny/agent/graph.py`, `guardrails.py`) — Giuseppe
- **Steps:** full run of B (`output/2026-12-07_19-48-28_b38aa239`), questions T12 (day 20), T17 (day 63), T18 (day 66).
- **Expected:** a tool call and the ground-truth amounts: transport €154.50 of €200.00; leisure in January 2027 €32.80; withdrawals in January 2027 €200.00.
- **Observed:** no tool is called and the answers give made-up amounts: "you spent 595.70 EUR on transport out of a limit of 200.00 EUR", "you spent 432.85 EUR on leisure", "you withdrew 189.50 EUR". The output guardrail allows all three.
- **Suggestion:** require a tool result for any amount in an answer (for example, the output check compares every amount with the tool results of the turn), and remind the model in the prompt that amounts may come only from tools.
