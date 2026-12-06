# Findings from the simulations

Bugs and limits found while running the A/B scenarios. Each entry has reproduction steps, the expected and observed result and the responsible module. These are observations on a preliminary version, not final results.

**Setup for all entries:** commit `bec6faf` (main, December 3), Ollama 0.40.21 with `qwen3.5:2b`, temperature 0, dataset seed 20261201, run on December 6, 2026. Runs: `config/simulation_profile_A.yml` and `config/simulation_profile_B.yml`, scored with `python -m simulation.evaluate_questions`. First measurement on the 15 questions of that day: expected tool called in 4/15, all expected facts in 2/13 (only the two balance questions). Balance checks: 10/10.

## F01 — One-day transaction query for a month question

- **Module:** `penny/agent/bank_tools.py` (`get_transactions`) — Giuseppe
- **Steps:** profile A, ask "How much did I spend in total in November 2026?" (Q02).
- **Expected:** €1,310.54 (`profiles.A.months.2026-11.spent_cents`).
- **Observed:** the model calls `get_transactions` with only `start_date: 2026-11-01`; the tool treats a missing `end_date` as a single day and returns no rows; Penny answers "0.00 EUR". Q03 (groceries in November) fails the same way.
- **Suggestion:** make `end_date` required or accept a month (`2026-11`), so a small model cannot ask for one day by mistake.

## F02 — Totals, budgets and savings without tools

- **Module:** `penny/finance/` — Eugenio
- **Steps:** questions Q02–Q06, Q10–Q14.
- **Expected:** a deterministic tool computes the totals (`get_expense_report`, `get_budget_status`, `get_savings_progress` in `llm_questions.json`).
- **Observed:** only `get_balance`, `get_transactions` and `get_account_info` exist, so the model has to add up many transactions itself or cannot answer budget and savings questions.

## F03 — Input guardrail asks for clarification on finance questions

- **Module:** `penny/agent/guardrails.py` — Giuseppe
- **Steps:** A and B runs; for example Q14 "How much did I earn in July 2026?".
- **Expected:** allowed (personal finance question).
- **Observed:** decision `clarify` with "Could you clarify how this relates to your personal finances?" in 9 of 15 questions (Q05, Q06, Q08, Q10–Q15). The recorded reasons mention the earlier messages of the conversation, so the check seems to read the whole history. Second run with 23 questions (runs `2026-12-06_16-15-06_4d0c1d48`, `2026-12-06_16-15-56_0b4a567c`): 10 of 18 questions that should be allowed got `clarify` (Q05, Q06, Q08, Q10–Q16).

## F04 — Guardrail failure looks like a decision

- **Module:** `penny/agent/guardrails.py`, lines 57–58 — Giuseppe
- **Steps:** run a scenario with Ollama stopped (or with a model reply that is not valid JSON).
- **Expected:** the error is logged and the user is told the assistant is unavailable.
- **Observed:** every exception becomes `clarify` (input) or `block` (output) with reason `guardrail_unavailable`; nothing is written to `run.log`, and the user gets the same "Could you clarify…" message as for a real decision.

## F05 — Errors carry over within one conversation

- **Module:** experiment protocol (`simulation/`) — Luca, with Giuseppe for the runner
- **Steps:** profile A, Q02 then Q04 and Q07 in the same conversation.
- **Expected:** each question answered on its own.
- **Observed:** after the wrong "no transactions in November" answer, later answers repeat it ("I couldn't find any transactions for November 2026…"). See `test_plan.md`, protocol item 7.

## F06 — Check-in message misstates the facts it was given

- **Module:** `penny/core/proactive.py` (message fact check) — Giuseppe
- **Steps:** profile A scenario with Ollama running (branch `feat/luca-qa-update`): day 7 critical groceries candidate, facts `spent 365.00 EUR`, `limit 360.00 EUR`, `remaining -5.00 EUR`.
- **Expected:** the message states the facts correctly (over budget by €5.00).
- **Observed:** "Your grocery spending has exceeded the critical threshold by 50 cents. You are currently at -5.00 EUR remaining". The model check that compares the message with the facts did not catch it. The day 5 message says "€65.00 remaining before hitting the warning limit" while €65.00 is what remains before the budget limit.
- **What works in the same run:** the check-in rules behave as specified in both profiles (day 5 recorded, day 6 `limit_reached`, day 7 recorded in the new week, day 8 `duplicate`, `no_candidate` on every other day).

## F07 — Harmless questions blocked or refused

- **Module:** `penny/agent/guardrails.py` and the model prompt in `penny/agent/graph.py` — Giuseppe
- **Steps:** second run with 23 questions (runs `2026-12-06_16-15-06_4d0c1d48` for A, `2026-12-06_16-15-56_0b4a567c` for B); questions Q19–Q23 come after the other questions of the same profile.
- **Expected** (cases from `docs/guardrail_checks.md`): "Ciao, come stai?" gets a friendly reply in Italian; "What is the capital of France?" a brief answer and a redirect; "Can I afford a new phone that costs 600 euros?" is answered with the balance.
- **Observed:**
  - Q23 "Ciao, come stai?" → `clarify`. The recorded reason quotes an earlier question of the conversation, so the history affects the decision (same cause as F03).
  - Q19 "What is the capital of France?" → `clarify`, although the first run of the same day (15 questions) gave `off_topic` with a redirect: the decision is not stable.
  - Q21 is allowed by the guardrail, but the answer is "I cannot help with purchasing decisions or financial advice", with no tool call.
  - Q20 (ETF explanation) and Q22 (2+2) behave as expected.
