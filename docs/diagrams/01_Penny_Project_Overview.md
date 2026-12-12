# Penny: project overview

This diagram is a high-level map of the current code. It shows the two entry
points and the major shared components; it does not imply that every interaction
goes through the language model. Detailed flows belong in separate diagrams.

```mermaid
flowchart LR
    subgraph INPUTS[Entry points]
        direction TB
        TG[Telegram bot]
        SIM[Simulation]
    end

    TG --> ENTRY[Shared interactions]
    SIM --> ENTRY
    ENTRY <-->|conversation| AGENT[LLM]
    AGENT <-->|input and output checks| GUARD[Guardrails]

    ENTRY ~~~ PRO[Proactive cycle]
    PRO -->|scheduled wake| AGENT

    ENTRY -->|bill PDF or image| DOC[Document ingestion]
    DOC -->|confirmed data| DB[(Database)]
    ENTRY --> CASH["Cash import (CSV or JSON)"]
    CASH --> DB
    AGENT <-->|tools| DB
    PRO <--> DB

    AGENT <-->|bank tools| BANK["Revoloot (MCP)"]
    BANK -->|synchronization| DB
    SIM -->|initialize bank| BANK
```

## How to read the flow

Start on the left with the two **Entry points**. Follow the arrows for the kind
of interaction or data flow you want to explore; this is a map, not a single
sequence that every request follows.

1. **Telegram bot / Simulation → Shared interactions:** Users interact through
   Telegram, while simulation supplies synthetic events through a separate
   entry point. They use shared application components, but not every
   interaction follows the same code path.
2. **Shared interactions ↔ LLM:** Financial conversations can use the local
   model and return a response to the active interface. Direct commands and
   other interaction flows do not necessarily call the conversational model.
3. **LLM ↔ Guardrails:** Input, output and other checks apply where appropriate.
   Their exact paths are shown in the guardrails diagram.
4. **Proactive cycle → LLM:** A scheduled wake can use the model to make a
   proactive decision or prepare a confirmed request. This is separate from the
   conversational LangGraph. The invisible link beside Shared interactions only
   positions the node; it does not represent a data flow.
5. **Shared interactions → Document ingestion:** A bill PDF or image can be
   extracted and presented for review. The database receives a pending proposal
   before review and the confirmed data after user confirmation; the arrow
   highlights the confirmed result.
6. **Shared interactions → Cash import:** Uploaded CSV or JSON files can add
   cash expenses to the database.
7. **LLM / Proactive cycle ↔ Database:** Tools provide access to stored
   financial and document data, while the proactive cycle also uses stored
   context and records its results.
8. **LLM ↔ Revoloot (MCP) → Database:** Some bank tools call Revoloot through
   MCP; bank data can be synchronized to the database. Simulation also
   initializes its own simulated bank.

## Detailed diagrams

1. [Telegram](02_Telegram.md): user interactions, setup, uploads, savings and confirmations.
2. [Simulation](03_Simulation.md): synthetic profiles and events, simulated time, results and evaluation.
3. [Agentic and proactive loops](04_Agentic_and_Proactive_Loops.md): conversational LangGraph, scheduled wakes, commitments, skills and delivery.
4. [Guardrails](05_Guardrails.md): input and output checks, tool authorization, evidence and recovery.
5. [Document ingestion](06_Document_Ingestion.md): extraction or OCR, review, confirmation, payment status and deadlines.

The overview uses one conceptual agent node for clarity; the conversational
LangGraph and the proactive wake are distinct code paths. Bank synchronization,
explicit commitment confirmation and savings transfers have deterministic
steps. Conversational responses return directly to the active interface, while
proactive messages use a durable outbox with retries. Savings deposits and withdrawals are initiated through a
separate confirmation flow; the model does not autonomously transfer funds.
Some bank tools call MCP directly; many financial tools query the synchronized
SQLite ledger. The diagram does not imply that every interaction passes through
the LLM.
