# Penny Agent — presentation speech

Draft for the eleven slides in [slide.pdf](slide.pdf). The times are estimates
based on the pace of the Pokerlog speech. Pause briefly when pointing at a
diagram or changing slides, and check the timing with a spoken rehearsal.

---

## Slide 1 — Penny Agent

**10s**

Good morning. We are the Loss AngeLess team, and this is Penny Agent.

## Slide 2 — Personal finance in a Telegram chat

**55s**

Penny helps users understand their finances through Telegram. They can ask about
their balance or spending, upload bills and cash expenses, and set alerts.

In this example from Profile B, the user asks about a six hundred euro phone.
Penny checks the balance and says it covers the price. This is a balance check,
so it does not consider every future expense.

Users can also request reminders and recurring reports. Savings transfers
require explicit confirmation.

After the initial setup, they can use commands such as budget and savings, or
write their questions in natural language.

## Slide 3 — Penny's architecture

**1m 5s**

On the left are two entry points: Telegram and a simulator. Both use shared
services and tools. The simulator tests Penny with synthetic users, without Telegram.

For conversations, a LangGraph workflow connects the local Qwen three point five
nine B model to tools. Guardrails check requests and responses. Some actions,
such as file uploads, follow their own paths.

Revoloot is our mock bank, connected through MCP. Penny's separate database
stores bills and cash imports.

The scheduled proactive cycle uses the same local model through a separate path.
It can send a message even when the user has not just asked a question.
We will look at this cycle in more detail shortly.

## Slide 4 — How Penny checks a reply

**1m 5s**

Follow the message from left to right. Input rules handle some known cases.
Otherwise, a model-based classifier checks the request. Penny can continue,
refuse or ask for clarification.

For an allowed request, the model can use tools to prepare an answer. Output
checks examine the response and available evidence.

For example, a financial amount should be supported by a successful tool
result. Tool requests are checked before they are executed.

If a draft is rejected, Penny can revise it. For missing evidence, it may retry
with read-only tools. If recovery fails, it sends a generic reply.

Here, Penny refuses an attempt to reveal the system prompt. These checks can
also make mistakes.

## Slide 5 — The mock bank and Penny's ledger

**1m**

Revoloot is our fake bank. Its database stores synthetic accounts, transactions
and savings transfers. An MCP server exposes five bank operations.

During setup, Penny copies the available history and looks for the latest salary
in the past twelve months. The user confirms it or enters another amount.

The diagram shows selected tables in Penny's separate database. Profiles have
accounts, documents and budgets. Transactions belong to an account and have a
category. Many financial analyses use this synchronized data.

Revoloot has its own clock, which controls which transactions are visible at
each point in a simulation.

Savings transfers require confirmation before they reach the bank.

## Slide 6 — How Penny reads a bill

**55s**

Users can upload a PDF or an image. Penny extracts PDF text directly and uses
OCR for scanned pages and images.

Penny proposes the vendor, amount and due date, then saves them for review.
The user can correct, confirm or reject the bill. Confirmation does not pay it.

This review is important when a field is missing or the extracted value is
incorrect. Penny keeps the proposed fields available for correction.

In Profile B, the user asked about bills due in the next week. Penny found the
saved gas bill and returned its amount and date.

## Slide 7 — When Penny sends a message first

**1m 10s**

At each scheduled wake, Penny first checks for a confirmed commitment, such as
a reminder, recurring report or budget alert. A ready message enters a
persistent delivery queue.

Otherwise, the model can inspect the user's finances using a Markdown skill,
preferences, recent history and read-only tools. It can share an observation,
offer a suggestion or stay silent. Messages are checked before entering the queue.

The queue records delivery status and supports attempts to deliver messages.
It also checks whether a message is still relevant before sending it.

In Profile A, the user confirmed an alert at twenty percent of the transport
budget. Penny later reported thirty-five euros spent out of one hundred and
twenty. This delivery was simulated.

## Slide 8 — Two synthetic profiles, 90 days each

**1m 5s**

We ran two independent simulations of ninety days each. Profile A has a more
stable income, while Profile B has a more variable income.

The charts show the previous twelve months of bank history. Income is on the
left, and net bank spending is on the right. Net spending accounts for refunds
and excludes cash purchases and withdrawals.

At the bottom is the daily flow. Penny processes all events first, including
messages, transactions, cash files and generated PDF bills. Only then does it
run the proactive wakes.

The scenarios also include service outages, so we can inspect Penny's behavior
when a component is temporarily unavailable.

The simulator bypasses Telegram and records the results for evaluation.

## Slide 9 — Penny used an expected tool in 24 of 30 cases

**1m 5s**

We evaluated questions using reference data. Penny called an expected tool in
twenty-four of thirty applicable cases. The other rows check expected values
and input guardrail decisions.

These checks are automatic. Finding a number does not prove the answer is
correct, so replies and tool calls still need review.

Each row covers only the questions with the reference information needed for
that check. The denominators are therefore different.

In this Profile A example, the user asked about December cash withdrawals.
The expected amount was two hundred euros. The model skipped the lookup, so
the output check blocked its draft. Penny avoided an unverified amount, but
the question remained unanswered.

## Slide 10 — Penny needs both evidence and context

**1m 15s**

In Profile B, Penny answered a question about January grocery spending. The user
then asked, “And on leisure in the same month?”

The input guardrail treated the follow-up as off-topic. Penny replied about
relaxation instead of checking the data. The expected spending was thirty-two
euros and eighty cents.

The examples show a missing lookup and lost context. Two synthetic profiles
and a mock bank cannot represent all real users.

Penny can answer financial questions and deliver alerts in these scenarios,
but we also found cases where it could not meet the user's request.

With more time, we would test more profiles and questions, investigate these
failures and improve the checks. We could also create spending charts for
Telegram and add buttons to explore purchases behind an alert.

## Slide 11 — Thanks for your attention

**10s**

Thank you for your attention. The QR code links to our GitHub repository.
