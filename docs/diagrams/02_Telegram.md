# Telegram entry point

This diagram shows what the user can do and receive in Telegram. The blocks
represent visible actions, choices and responses; internal processing is covered
in the other diagrams. The LLM labels indicate where the model may be involved.

```mermaid
flowchart LR
    START([Open Telegram chat]) --> HELP[Use help or menu]
    START --> SETUP{Setup complete?}
    HELP --> MENU[See commands]
    SETUP -->|No| WIZARD[Complete initial setup]
    WIZARD -.->|Next interaction| ACTION{Choose an interaction}
    SETUP -->|Yes| ACTION

    ACTION -->|Question or /balance| QUESTION[Ask about finances]
    QUESTION -->|Conversational LLM| REPLY[Receive answer]

    ACTION -->|Settings| SETTINGS[Set budget, income or proactivity]
    SETTINGS --> SETTINGS_REPLY[Receive prompts and result]

    ACTION -->|Savings| SAVINGS[View savings or choose transfer]
    SAVINGS -->|View balance| SAV_REPLY[Receive result]
    SAVINGS -->|Deposit or withdraw| AMOUNT[Enter amount]
    AMOUNT --> SAV_CONFIRM{Confirm transfer?}
    SAV_CONFIRM -->|Change| AMOUNT
    SAV_CONFIRM -->|Confirm or cancel| SAV_REPLY[Receive result]

    ACTION -->|Reminder, report or alert| REQUEST[Describe request]
    REQUEST -->|LLM may interpret| DETAILS[Review details]
    DETAILS -->|Provide missing details| REQUEST
    DETAILS -->|Confirm or cancel| COMMIT_REPLY[Receive result]
    ACTION -->|/commitments| MANAGE[View, edit or cancel requests]
    MANAGE --> COMMIT_REPLY

    ACTION -->|CSV or JSON| CASH[Upload cash expenses]
    CASH --> CASH_REPLY[Receive import result]
    ACTION -->|PDF or image| DOC[Upload document]
    DOC -->|Proposal| REVIEW[Review proposed fields]
    DOC -->|Duplicate or error| DOC_REPLY[Receive result]
    REVIEW -->|Correct fields| REVIEW
    REVIEW -->|Confirm or cancel| DOC_REPLY[Receive result]

    PRO([Proactive message]) --> NOTICE[Receive message in chat]

    style START fill:#dbeafe,stroke:#2563eb,stroke-width:3px,color:#172554
    style PRO fill:#d8f3dc,stroke:#277a45,stroke-width:3px,color:#173b25
```

## How to read the flow

Start at the blue **Open Telegram chat** node. Help and the command menu are
available during setup as well as afterwards.

1. **Setup complete?** If setup is incomplete, follow **Complete initial
   setup**. Penny asks for the user's name and employment, asks the user to
   connect Revoloot, and then offers the latest recognized salary for
   confirmation or asks for a monthly income. Once setup is complete, the user
   can start a new interaction.
2. **Choose an interaction:** After setup, the user can ask a financial
   question or use `/balance`, change settings, use savings, request or manage
   proactive commitments, or upload a file.
3. **Financial question:** The conversational agent uses the LLM and returns an
   answer in the chat. The guardrails and tool paths are explained in the linked
   diagrams below.
4. **Settings:** The user follows prompts to configure a budget, reference
   income or proactive preferences, and receives the result.
5. **Savings:** The user can view the savings balance or choose a deposit or
   withdrawal. A transfer requires an amount and explicit confirmation; the user
   can change the amount or cancel.
6. **Commitments:** The user can request a financial reminder, recurring report
   or threshold alert. Penny may use the LLM to interpret the request and ask for
   missing details before presenting it for confirmation. `/commitments` lists
   existing requests and allows the user to edit or cancel them.
7. **Files:** CSV and JSON files import cash expenses and return an import result.
   A PDF or image can produce a document proposal for correction, confirmation
   or cancellation; a duplicate or an extraction error receives a result.
8. **Proactive message:** The green entry point represents a message Penny sends
   independently of a new user message. It is delivered to the Telegram chat.

Help and menu are also available during setup; unknown commands return guidance.
Only the configured private chat is accepted. Setup, settings, savings and
document review can involve several messages. Savings transfers require explicit
confirmation. For commitments, Penny may ask for missing details before a
proposal can be confirmed; listing and cancellation do not necessarily use the
LLM. Editing or cancelling an existing commitment also requires confirmation.
A proactive message can also be generated with the model, and is delivered
through the persistent outbox. See [agentic and proactive loops](04_Agentic_and_Proactive_Loops.md),
[guardrails](05_Guardrails.md) and [document ingestion](06_Document_Ingestion.md)
for the corresponding internal flows.
