# Simulation entry point

A run is isolated from Telegram and uses the same service, financial tools,
document pipeline and proactive engine with a simulated clock. Real-model and
scripted runs have different purposes and must not be reported as equivalent.

```mermaid
flowchart TD
    START([Start simulation]) --> LOAD[Load scenario]
    LOAD --> INIT[Initialize run]
    INIT --> DAY[Simulated day]
    DAY -->|through previous day| SYNC[Bank sync]
    SYNC --> EVENTS{More events today?}

    EVENTS -->|message| CHAT[Conversation and dialogs]
    EVENTS -->|transaction| BANK[Simulated bank]
    EVENTS -->|CSV or JSON| CASH[Cash import]
    EVENTS -->|PDF or image| DOC[Document ingestion]
    EVENTS -->|outage or candidate| TEST[Simulation controls]

    CHAT --> EVENTS
    BANK --> EVENTS
    CASH --> EVENTS
    DOC --> EVENTS
    TEST --> EVENTS
    EVENTS -->|No| WAKE[Proactive wakes]
    WAKE -->|simulated delivery| RECORD[Record results]
    RECORD --> MORE{More days?}
    MORE -->|Yes| DAY
    MORE -->|No| SAVE[Save run]
    SAVE -.->|separate checks| EVAL[Evaluate results]
    style START fill:#d8f3dc,stroke:#277a45,stroke-width:3px,color:#173b25
```

## How to read the flow

1. **Start simulation:** Start a run independently of Telegram.
2. **Load scenario:** Load the synthetic profile, financial history and scheduled events.
3. **Initialize run:** Create an isolated run folder, bank and Penny database, and connect Revoloot through MCP.
4. **Simulated day:** Set the simulated clock to the current day.
5. **Bank sync:** Synchronize bank transactions through the previous day. A failed sync is recorded.
6. **More events today?** Process each event in scenario order. Messages, bank transactions, cash files, documents and simulation controls follow different paths. When one event finishes, return to this decision for the next event.
7. **Proactive wakes:** Once all events for that day have been processed, run the scheduled proactive wakes and simulate any deliveries. A day can also have no scenario events.
8. **Record results:** Record event results, proactive decisions and simulated deliveries.
9. **More days?** Repeat the daily cycle, or save the completed run.
10. **Evaluate results:** Separate checks can compare the saved run with independent expected data. Some checks also happen during the run.

The simulation processes all events for a day before its proactive wakes, even
when a wake has a morning time. Events and wakes are not interleaved by time of
day. In Telegram, user interactions can occur before or after a scheduled wake.

Conversational and proactive model use can be configured independently;
scripted alternatives support reproducible checks and are not equivalent to
model runs. The output folder is not a real Telegram session, and a simulated
send is not a real Telegram delivery.
