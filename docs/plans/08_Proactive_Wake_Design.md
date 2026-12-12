# Proactive wake design

This document describes the intended autonomous wake on the `integration` branch.
Explicitly confirmed user commitments are handled with priority by the existing
scheduler and delivery queue. A scheduled wake is an opportunity to speak, not a
promise that a message will be sent.

```mermaid
flowchart TD
    A[Scheduled wake: skill index, date, preferences, compact history] --> B{Choose one path}
    B -->|One financial area| C[Load the selected area's skill]
    C --> D[Use read-only tools for that area]
    D --> E{Evaluate the result}
    E -->|Inform| F[Prepare an evidence-backed message]
    E -->|Education| G[Load the education skill]
    E -->|Silent| H[Record a silent wake]
    B -->|Education| G
    G --> I{Is a generic suggestion useful?}
    I -->|Yes| J[Prepare one generic financial suggestion]
    I -->|No| H
    F --> K[Output guardrail and durable delivery]
    J --> K
```

- Before choosing, Penny reviews recent checks, their areas and outcomes, and
  previously delivered messages. It may revisit an area when new data warrants it.
- A wake can inspect at most one financial area: budget, report, comparison,
  transactions or documents. The education skill can be opened after that check.
- Penny cannot immediately finish silently: it must first choose an area or the
  education skill. After reading the education skill it may still choose silence.
- An informational message uses verified facts; a generic suggestion must not ask for a reply or assert personal facts. Both pass the output guardrail.
- The technical limit is ten tool calls and ten model turns per wake. A limit
  failure remains visible rather than being recorded as intentional silence.
- History is bounded to the last 15 checks and the last 15 delivered messages.
  Delivered text is capped at 400 characters and the context states this limit.
  This is guidance for the model, not a guarantee of semantic deduplication.
- The model retains the selected skill, tool results and decision in one wake
  context. The separate output evaluator checks safety before delivery.