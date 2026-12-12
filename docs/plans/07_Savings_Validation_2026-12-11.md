# Savings validation — 11 December 2026

## Scope and environment

Code tested: `a66a1de` on `savings` (before this report commit). Profile A and B
each ran days 1–10 of the 90-day scenario with their 12-month synthetic history,
the real `qwen3.5:9b-q4_K_M` model, context 8192, real OCR and local MCP.
During inference Ollama reported 85% GPU / 15% CPU on the NVIDIA RTX 5060 Laptop GPU.
Runs are independent; test data is fictional. Output folders are local artifacts,
not committed experiment results.

- A: `output/2026-12-11_12-35-10_6542adda`
- B: `output/2026-12-11_12-38-53_cbbfd911`
- Checks: `output/savings_block4_A_checks.json`, `output/savings_block4_B_checks.json`
- Question evaluations: `output/savings_block4_A_questions.json`, `output/savings_block4_B_questions.json`

## Results

- Both runs reached day 10. All four savings checkpoints per profile passed:
  confirmed deposit and withdrawal, cancellation and insufficient funds. The bank
  and Penny transfer histories matched. The `savings`, balance, document, wake,
  threshold-candidate, deduplication, delivery, decision and unexpected-error
  checks passed. B's cash-import check passed. Short-run checks without relevant
  events, including monthly category totals, were skipped; a pass is not proof
  of full 90-day or real-model proactive delivery.
- Each run recorded 30 wakes: 22 `no_new_facts`, eight `model_silent`, zero
  errors and zero delivered messages. No savings suggestion was sent in either
  run. A separate direct read-only call to `suggest_savings` with A's synthetic
  data returned `None`. Silence is permitted, but the real-model suggestion,
  delivery and acceptance path remains unverified end to end.
- The Telegram bot was tested with a fresh synthetic A session. A confirmed
  EUR 10 deposit and EUR 4 withdrawal left EUR 6 in savings and EUR 12,928.97
  in the bank account. A cancelled EUR 5 deposit and an attempted EUR 100
  withdrawal did not add transfers. Both databases contained the same two
  transfers totaling EUR 6. The user's savings question returned EUR 6 using
  `get_savings_status`; the `/balance` agent log recorded EUR 12,928.97 using
  `get_balance`. The user confirmed the former response; the latter was observed
  in the log. The temporary test bot was stopped after the test.

## Findings and follow-up

1. **B, lowest-income question (Giuseppe: agent and date integration).** On day 4,
   the question asked for the lowest month of the last year. The model called
   `get_monthly_income` for January–December 2025 and answered December 2025,
   EUR 2,024. The scenario's expected rolling historical period identifies August
   2026, EUR 577. Verify the intended period and correct tool arguments or ask
   for clarification when wording is ambiguous.
2. **B, August budget question (Eugenio: financial behaviour; Giuseppe: output
   guardrail).** The budget tool returned critical categories including transport
   (EUR 595.70 spent against EUR 200), but the output guardrail rejected the
   response and Penny returned an inability-to-verify message. Review the
   interaction between the tool evidence and the output evaluator.
3. **Proactive savings suggestion (Giuseppe).** Neither 10-day run delivered a
   suggestion. The deterministic previous block tested scheduling and confirmation,
   but these real runs do not establish that the real model produces and delivers
   a suggestion. The current trace does not distinguish an unattempted suggestion
   from a deliberate decision not to suggest; improve diagnostics before drawing
   conclusions about the cause.
4. **A, November budget evaluation (Eugenio/Luca).** The evaluator reports one
   of three expected facts: the user asked for the remaining amount, and Penny
   returned the correct EUR 34.60, without also returning the spent and limit
   values demanded by the evaluation. Review the scoring expectation before
   counting this as an answer failure.

No 90-day real-model run or live Telegram delivery of a proactive savings
suggestion was performed in this validation.
