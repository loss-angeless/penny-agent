# Penny architecture

These diagrams describe the current implementation. Scheduled, simulated delivery
is not proof of real Telegram delivery, and model-generated decisions remain
subject to the guardrails and tool results.

## Conversation and guardrails

```mermaid
flowchart TD
  U[User message] --> I[Input rules and classifier]
  I -->|Blocked or ambiguous| R[Refusal or clarification]
  I -->|Allowed| A[LangGraph agent and permitted tools]
  A <--> T[Read-only or authorized tools]
  A --> G[Output evidence and safety checks]
  G -->|Verified| O[Response]
  G -->|Rejected| F[Bounded correction or safe fallback]
  F --> O
```

## Proactive wake and delivery

```mermaid
flowchart TD
  W[Scheduled wake] --> P{Proactivity enabled?}
  P -->|No| Q[Paused]
  P -->|Yes| C{Explicit commitment due?}
  C -->|Yes| D[Prepare requested commitment]
  C -->|No| E[Load history, preferences and skill index]
  E --> A{Choose an area}
  A -->|Finance or documents| S[Load area skill and read-only tools]
  S --> J{Choose outcome}
  A -->|Education| L[Load education skill]
  J -->|Education| L
  J -->|Inform| V[Validate referenced facts]
  J -->|Silent| H[Record silent wake]
  L -->|Suggest| K[Validate generic suggestion]
  L -->|Silent| H
  D --> B{Ready?}
  V --> B
  K --> B
  B -->|Yes| X[Persist outbox and reserve identities]
  B -->|No| H
  X --> Y[Recheck and deliver]
  Y --> Z[Record sent, retry, uncertain or cancelled]
```

An optional savings proposal can also be queued when no other content was
selected. Explicit commitments take priority at a wake.

## Financial data and documents

```mermaid
flowchart LR
  B[Revoloot mock bank] -->|MCP synchronization| DB[(Penny SQLite)]
  CSV[Cash CSV or JSON] -->|Validate and deduplicate| DB
  PDF[Bill PDF] --> EX[Text extraction or OCR]
  EX --> PR[Review and confirmation]
  PR --> DOC[(Confirmed bill and payment state)]
  DB --> FT[Financial tools and calculations]
  DOC --> DT[Document tools and deadline candidates]
  FT --> AG[Agent or scheduled wake]
  DT --> AG
```

## Savings transfer

```mermaid
flowchart LR
  U[User chooses deposit or withdrawal] --> A[Enter amount]
  A --> C{Explicit confirmation}
  C -->|Cancel| X[No transfer]
  C -->|Confirm| B[Bank validates and records transfer]
  B --> D[Update account and savings balances]
  D --> R[Display result]
```

## Simulation

```mermaid
flowchart LR
  H[Profile and twelve-month history] --> S[Isolated simulated bank and database]
  T[Ninety-day events] --> S
  S --> P[Shared service, tools and proactive scheduler]
  P --> O[Events, inputs, logs and delivery results]
  O --> V[Checks against independent expected results]
```
