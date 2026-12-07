# Penny — slide outline (10 minutes)

> Draft, December 6, 2026. Little text on the slides: the explanation is spoken. `[TO MEASURE]` = numbers from the frozen-version runs only. Speakers `[TO CONFIRM]`.

| # | Time | Slide (what is on screen) | What is said |
|---|---|---|---|
| 1 | 0:30 | **Penny** — logo, team names | One sentence: a local personal finance agent on Telegram |
| 2 | 1:30 | Architecture diagram (from the report) | Telegram → LangGraph agent → local LLM ≤10B; one MCP server (Revoloot); SQLite; two ingestion paths |
| 3 | 1:00 | Three icons: *exact data*, *small model*, *safety* | Why structured data and deterministic calculations instead of RAG; why guardrails and a tool allow-list |
| 4 | 1:00 | Two profile cards: A stable, B variable — one income chart each | Synthetic data, 12 months, fixed seed; B crosses a budget threshold |
| 5 | 3:00 | **Live demo** (see `demo_script.md`) | Balance, a question, a bill upload, a budget alert |
| 6 | 1:30 | Results table: 4–5 rows, A vs B | Only measured numbers: [TO MEASURE] |
| 7 | 1:00 | Two columns: *works* / *limits* | What we learned: tool design matters more than prompts for a 2B model; guardrail false blocks [TO MEASURE] |
| 8 | 0:30 | "Questions?" | — |

Backup slides (not presented, for questions): guardrail examples, check-in rules, document pipeline, test matrix.
