# Guardrails

The guardrails combine deterministic checks, model classification and evidence
validation. They reduce risk but do not guarantee that the model never makes a
mistake. Direct command and wizard paths are handled by their own validation.

```mermaid
flowchart TD
    U([User message]) --> RULE[Input rules]
    RULE -->|Recognized| ROUTE[Route request]
    RULE -->|Needs classification| EVAL[LLM input check]
    EVAL -->|Decision| ROUTE
    EVAL -->|Unavailable| ERROR[Temporarily unavailable]
    ROUTE -->|Allowed| MAIN[Conversational LLM]
    ROUTE -->|Off-topic| FRIENDLY[Safe redirection]
    ROUTE -->|Blocked or unclear| REFUSE[Refuse or clarify]
    ERROR --> ANSWER[Final response]
    REFUSE --> ANSWER

    MAIN -->|Tool request| AUTH[Tool authorization]
    AUTH -->|Allowed| TOOLS[Run tools]
    AUTH -->|Denied| DENIED[Reject tool request]
    TOOLS --> MAIN
    DENIED --> MAIN
    MAIN -->|Draft| OUTPUT{Response path}
    FRIENDLY --> OUTPUT

    OUTPUT -->|Templates or operation result| DIRECT[Verified response]
    DIRECT --> ANSWER
    OUTPUT -->|Off-topic response| SEM[LLM output check]
    OUTPUT -->|Other responses| EVIDENCE[Evidence checks]
    EVIDENCE -->|Valid| SEM
    EVIDENCE -->|Rejected or missing| RECOVER{Recovery}
    SEM -->|Approved| ANSWER
    SEM -->|Rejected| RECOVER
    RECOVER -->|Correct draft| EVIDENCE
    RECOVER -->|Retrieve missing evidence| MAIN
    RECOVER -->|Unavailable or unsuccessful| FALLBACK[Safe fallback]
    FALLBACK --> ANSWER
    style U fill:#dbeafe,stroke:#2563eb,stroke-width:3px,color:#172554
```

## How to read the flow

Start at the blue **User message** node. This flow describes conversational
guardrails; proactive messages have their own validation paths.

1. **User message → Input rules:** Apply deterministic checks to the message.
   Some known cases, such as greetings or attempts to override instructions, can
   be recognized here.
2. **Input rules → Route request / LLM input check:** Route recognized cases
   directly. Otherwise, a model-based evaluator classifies the request. If the
   evaluator remains unavailable after retries, return a temporary error.
3. **Route request:** Allowed requests go to the conversational LLM. Harmless
   off-topic messages follow a redirection path; blocked or unclear requests
   receive a refusal or a request for clarification.
4. **Conversational LLM → Tool authorization:** If the model requests a tool,
   check whether it is allowed. Write operations also require authorization.
5. **Run tools / Reject tool request:** Run an allowed tool or reject the call.
   The result returns to the model so it can continue and prepare a response.
6. **Draft → Response path:** Choose the output path appropriate to the
   response. Redirections also reach this step.
7. **Verified response:** Some predefined replies and verified operation results
   can go to the final response without an LLM output evaluation.
8. **LLM output check:** An off-topic response can go directly to the LLM output
   check. The evaluator checks safety and, where applicable, consistency with
   the request and available evidence.
9. **Evidence checks:** Other responses first undergo applicable evidence
   checks. Valid responses proceed to the LLM output check; rejected responses
   or missing evidence lead to recovery.
10. **Recovery:** Depending on the problem and remaining attempts, Penny may
    correct the draft and check it again, return to the model to retrieve missing
    evidence with read-only tools, or use a safe fallback.
11. **Final response:** Return the approved answer, refusal, clarification,
    temporary error or fallback to the active interface.

During proactive wakes, evidence-backed messages and generic suggestions have
separate validation paths before delivery. Authorization is checked before a
write; an output check cannot undo a write already performed.

Output paths depend on the response: verified templates and operation results
can bypass the LLM output evaluator. Other responses use the applicable evidence
and safety checks; off-topic responses can go directly to the LLM output check.
Recovery is bounded and may retry a draft or return to the conversational model
with read-only tools. If recovery is unavailable or fails, a safe fallback is
returned. The arrows summarize these alternatives rather than implying that
every rejected response is retried.
