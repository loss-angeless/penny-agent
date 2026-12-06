# Penny — report draft

> **Draft, December 6, 2026.** Maximum three pages in the final version. Do not repeat the assignment. `[TO MEASURE]` marks numbers that come only from the frozen-version runs (after December 10); `[TO CONFIRM: …]` marks choices still open. Results from the preliminary runs of December 6 are **not** final and are not quoted here (see `simulation/findings.md`).

## 1. Architecture and harness

```mermaid
flowchart LR
    U[User] -->|messages, files| T[Telegram bot]
    S[Simulator<br/>YAML scenarios A/B] -->|same service| P
    T --> P[PennyService]
    P --> G[LangGraph agent]
    G --> IG[Input guardrail] --> M[Local LLM<br/>Ollama qwen3.5:2b] --> OG[Output guardrail]
    M <-->|read-only tools| BT[Bank tools]
    BT -->|MCP stdio| R[Revoloot mock bank<br/>bank.db]
    BT --> L[(Penny SQLite<br/>state.db)]
    P -->|PDF / image| D[Document pipeline<br/>text + OCR + rules]
    D --> L
    C[Daily check-in scheduler] -->|candidates source/event_id/facts| PD[Proactive decision] --> T
```

- **Interface:** a Telegram bot (`python-telegram-bot`) with an onboarding wizard; the same `PennyService` is used by the simulator, so Telegram and simulations exercise the same code.
- **Model:** an instruct model with at most 10B parameters, run locally with Ollama: `qwen3.5:2b`, temperature 0 `[TO CONFIRM: final model]`.
- **Agent loop:** a LangGraph graph: input guardrail → model ⇄ tools → output guardrail. Only tools named in an allow-list can be called; by default the three read-only bank tools.
- **Data access:** one MCP server, the fictional bank Revoloot, over stdio. Penny synchronises its own SQLite ledger from it before each read; the bank's simulated clock hides future transactions.
- **Two ingestion paths:** bank transactions (MCP sync, or CSV/JSON import with deduplication on `(account_id, external_id)`) and documents (PDF or image → text/OCR → rule-based fields → user confirmation). A document never changes the balance.
- **Proactive behaviour:** a daily scheduler collects structured candidates; the model may select one or stay silent; a deterministic check enforces the user's weekly limit and never sends the same event twice.

## 2. Key decisions

| Decision | Why |
|---|---|
| Mock bank behind MCP instead of a real provider | Reproducible data, no real credentials, the same interface a real bank adapter would use |
| Structured SQLite data, no vector DB or RAG | Questions are about amounts, dates and categories: exact queries are reliable and testable; embeddings would add error without benefit |
| Deterministic calculations in Python, the model only explains them | A small model cannot add up hundreds of transactions reliably; amounts are integer cents formatted before they reach the model |
| Guardrails on input and output, tool allow-list | Prompt injection and out-of-scope requests (e.g. stock picking) are refused; the model cannot call tools it was not given |
| Proactive messages from structured events, with limits | No message without an event; weekly cap and deduplication are code, not model behaviour |
| Two artificial profiles and a ground truth computed without the LLM | Correctness is defined before seeing the answers |

## 3. Method

- **Data:** two fictional profiles, 12 months each (December 2025 – November 2026), generated with a fixed seed: A is a public employee with stable income; B has variable income, low-cash months and at least one critical budget month. The same canonical dataset is exported to the mock bank, CSV and JSON. Separate demo transactions in December push one budget from ok to warning (80%) to critical (100%).
- **Documents:** 7 synthetic documents derived from the ledger (bills, a supermarket receipt, an invoice and one scanned image), with labels that never come from OCR.
- **Ground truth:** balances, monthly/weekly/category totals, budget levels, savings progress and the latest bill per service, computed by a separate script from the exported files; 16 hand-worked edge cases (refunds, interval limits, double import, exact thresholds).
- **Simulations:** each profile runs alone for 14 simulated days in a fresh database: history load, standard questions, document upload with optional user review, demo transactions with expected balances, synthetic check-in candidates.
- **Evaluation:** 23 standard questions with intent, expected tool and expected facts (including 2 abstention, 2 document, 2 refusal and 5 harmless questions that must not be blocked). A question passes if the expected tool is called, every expected fact is in the answer and no number is invented. Each question is repeated 3 times for stability. `[TO CONFIRM: one conversation per question]`

## 4. Results

All numbers below are `[TO MEASURE]` on the frozen version (commit `[TO MEASURE]`).

| Check | Profile A | Profile B |
|---|---|---|
| Balance checks passed | [TO MEASURE] | [TO MEASURE] |
| Expected tool called | [TO MEASURE] | [TO MEASURE] |
| Questions with all facts correct | [TO MEASURE] | [TO MEASURE] |
| Abstention / refusal correct | [TO MEASURE] | [TO MEASURE] |
| Same outcome in 3 repetitions | [TO MEASURE] | [TO MEASURE] |
| Document fields correct before review | [TO MEASURE] | [TO MEASURE] |
| Budget alerts (ok → warning → critical, no repeats) | [TO MEASURE] | [TO MEASURE] |
| Check-in rules (limit, duplicates, silence without events) | [TO MEASURE] | [TO MEASURE] |
| Automated tests passed | [TO MEASURE] | |
| Median answer time | [TO MEASURE] | [TO MEASURE] |

Differences between the profiles (budgets, alerts, savings): [TO MEASURE].

Errors found and fixed during integration: [TO MEASURE — summary of `simulation/findings.md`].

## 5. Limits

- A 2B model chooses tool arguments badly when the tool interface is loose (e.g. a single date for a month); deterministic tools reduce, but do not remove, wrong answers. [TO MEASURE: how often]
- Guardrails based on the same small model can block legitimate questions or let some injections through; they are not a security boundary.
- Document understanding covers structured bills, receipts and invoices with explicit labels; long or unusual documents and semantic questions about contract clauses are not reliably supported. OCR quality depends on Tesseract and the image. [TO MEASURE]
- All data is synthetic; the mock bank does not model real banking APIs, delays or errors.
