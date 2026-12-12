# Agentic and proactive loops

Penny has a conversational LangGraph and a separate scheduled proactive flow.
They share a local model and application tools but do not follow the same path.
Start at the blue node for a user message, or at the green node for a scheduled
proactive wake.

This diagram shows where checks and their outcomes appear in the flows. For how
input and output guardrails work, including redirection, refusal, clarification,
correction and fallback, see [Guardrails](05_Guardrails.md). The correction path
below is simplified: recovery can return to the conversational model before a
response is produced.

```mermaid
flowchart TD
    MSG([User message]) --> INPUT[Input guardrail]
    INPUT -->|Allowed| MODEL[Conversational LLM]
    INPUT -->|Off-topic, blocked or unclear| SAFE[Redirect, refuse or clarify]
    MODEL -->|Tool call| PERM[Tool authorization]
    PERM --> TOOL[Run tool]
    TOOL --> MODEL
    MODEL -->|Draft answer| OUTPUT[Output checks]
    OUTPUT -->|Approved| RESPONSE[Return response]
    OUTPUT -->|Rejected| RECOVER[Correct or fall back]
    RECOVER --> RESPONSE

    CLOCK([Scheduled wake]) --> ENABLED{Proactivity enabled?}
    ENABLED -->|No| PAUSE[Paused]
    ENABLED -->|Yes| DUE{Commitment due?}
    DUE -->|Yes| REQUIRED[Prepare commitment]
    DUE -->|No| CONTEXT[Load context]
    CONTEXT --> SELECT[Choose area]
    SELECT -->|Financial or document area| SKILL[Load selected skill]
    SKILL --> READ[Use read-only tools]
    READ --> DECIDE{LLM decision}
    SELECT -->|Education| EDUC[Load education skill]
    DECIDE -->|Inform| FACTS[Validate facts]
    DECIDE -->|Education| EDUC
    DECIDE -->|Silent| SILENT[Record silence]
    EDUC -->|Generic suggestion| ADVICE[Validate suggestion]
    EDUC -->|Silent| SILENT
    REQUIRED -->|Prepared| QUEUE[Persist in outbox]
    REQUIRED -->|Unavailable or blocked| FAILURE[Record failure]
    FACTS -->|Approved| QUEUE
    ADVICE -->|Approved| QUEUE
    FACTS -->|Blocked or error| FAILURE
    ADVICE -->|Blocked or error| FAILURE
    ADVICE -->|Duplicate| SILENT
    QUEUE --> SEND[Check and deliver]
    SEND --> STATUS[Record delivery status]

    style MSG fill:#dbeafe,stroke:#2563eb,stroke-width:3px,color:#172554
    style CLOCK fill:#d8f3dc,stroke:#277a45,stroke-width:3px,color:#173b25
```

## How to read the flow

### Conversation: blue entry point

1. **User message → Input guardrail:** Check the user's message.
2. **Conversational LLM:** If allowed, the message goes to the model. Other
   outcomes may redirect, refuse or ask for clarification.
3. **Tool authorization → Run tool:** If the model requests a tool, check the
   request and run it when permitted. Its result returns to the model, which
   can continue the conversation or request another tool.
4. **Output checks:** Check the proposed response and, where applicable, its
   supporting evidence.
5. **Return response:** Return an approved response to the active interface. If
   a check rejects it, correction or a safe fallback may be needed. See the
   [guardrails diagram](05_Guardrails.md) for these checks and outcomes.

### Proactivity: green entry point

1. **Scheduled wake → Proactivity enabled?:** At a scheduled wake, check whether
   proactivity is enabled. If not, the wake is paused.
2. **Commitment due?:** Check for a confirmed reminder, recurring report or
   threshold alert that is due. Explicit commitments take priority.
3. **Prepare commitment:** If one is due, prepare it for delivery. If preparation
   fails or is blocked, record the outcome.
4. **Load context → Choose area:** Otherwise, load context such as preferences,
   recent history and the skill index; the model chooses an area to explore.
5. **Load selected skill → Use read-only tools:** For a financial or document
   area, read its skill and use the available read-only tools. The model then
   decides whether to inform, choose education or stay silent. Education can
   also be selected directly.
6. **Validate facts / Validate suggestion:** Check the proposed content. A
   duplicate suggestion leads to silence; blocked content or errors are recorded.
7. **Persist in outbox → Check and deliver:** Save an approved message in the
   persistent outbox, then recheck it and attempt delivery. Record the outcome.

At most one financial area is inspected in a wake; education may be selected
instead or after that check. Technical limits and failures are recorded separately
from intentional silence. An optional savings proposal has its own confirmation
flow and does not transfer money by itself.
