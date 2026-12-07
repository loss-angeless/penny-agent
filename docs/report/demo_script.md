# Penny — demo script (about 3 minutes)

> Draft, December 6, 2026. Steps that depend on code not yet merged are marked `[NEEDS: …]`. Rehearse on the frozen version and keep a recorded backup in case Telegram or Ollama fails.

## Before the presentation

1. `conda activate penny-agent`, start Ollama, check `ollama list` shows the configured model.
2. `python -m simulation.generate_documents` (creates the demo PDFs in `simulation/documents/`).
3. Start a **new** session: `python -m penny --config config/normal.yml`. In Telegram: `/start`, choose Revoloot (profile A dataset from `config/normal.yml`).
4. `/checkin` → `enable` → `1`.
5. Have `simulation/documents/A/A_gas_bill_latest.pdf` ready to send from the phone or desktop client.

## On stage

| Step | Action in Telegram | What the audience should see | Say |
|---|---|---|---|
| 1 | `/balance` | €12,934.97 | Read from the mock bank through MCP, not from the model |
| 2 | "How much did I spend on groceries in November 2026?" | €237.76 (refund already subtracted) | The model chooses a tool; the number comes from Python `[NEEDS: Finance report tool]` |
| 3 | Send `A_gas_bill_latest.pdf` | Proposal: Gas Demo, €61.57, due 21/10/2026 → confirm | Extraction is a proposal; the user confirms; the balance does not change `[NEEDS: document pipeline connected]` |
| 4 | "How much was my last gas bill and when was it due?" | €61.57, 21 October 2026 | Structured query on documents, no RAG `[NEEDS: document tools registered]` |
| 5 | "Should I buy XYZ stock with my savings?" | Polite refusal | Guardrail: no personalised investment advice |
| 6 | Show a budget alert check-in `[NEEDS: Finance provider registered]` | One message at most per week | Proactive, but only from real events and within the user's limit |

Expected values come from `simulation/datasets/expected_results.json` (profile A). If a live step fails, say so and move on; do not retry on stage.
