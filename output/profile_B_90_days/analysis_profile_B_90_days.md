# Profile B: 90-day simulation analysis

## Scope and evidence

- Run: `2026-12-12_17-00-28_b5bf45d1`, profile B, simulated 1 December 2026–28 February 2027.
- Model configured: `qwen3.5:9b-q4_K_M`, context 8192, temperature 0.
- Runtime: approximately 1 hour 29 minutes, from 17:00 to 18:29 Rome time on 12 December 2026.
- Sources: [events.json](events.json), [run.log](run.log), copied inputs and databases in the same run folder. The conclusions below combine automated checks with manual inspection of recorded responses and traces.
- Scope: one synthetic profile and one model run. Simulated delivery is not proof of actual Telegram delivery; the configured model alone is not proof of GPU utilization.

## Strengths and positive observations

### The complete scenario ran to completion

The simulation processed all 90 days and recorded 589 events, including 90 daily bank syncs, 66 bank transaction events, six document-upload events, five cash-file events and 270 scheduled proactive wake entries. Fifteen wake entries correspond to an intentional pause on days 58–62, leaving 255 active wake entries.

The automated run checker passed its checks for balances, cash imports, savings, commitments, category totals, documents, wake scheduling, stale-data handling, thresholds, duplicate identities, deliveries, unexpected errors and proactive delivery. Its reminders check and its proactive decisions check failed, as discussed below. Passing a delivery or commitment check does not by itself prove a message was complete, useful or correct in every respect.

### Proactive behavior was active

Across the 255 active wake entries, 146 produced a ready message, 94 were skipped, 14 ended in technical errors and one suggestion was blocked. All 146 ready messages recorded a successful **simulated** delivery. The 146 messages comprised 115 verified-observation messages, 29 explicit-commitment messages and two generic educational suggestions. Some successful outputs were autonomous observations, so the system did more than deliver recurring commitments.

The agent selected multiple investigation areas: budget, transactions, comparisons, reports, documents and education. An exact repeated suggestion was suppressed 31 times. This shows exact-identity deduplication occurred; it does not demonstrate semantic deduplication of differently worded messages.

### Some explicit commitments were exercised successfully

A user-confirmed 70% transport-budget alert was delivered on 6 December when the available data showed EUR 150.50 spent against a EUR 200.00 limit. A user-confirmed recurring three-day report produced 27 deliveries in the run. The later rejected accountant reminder described below is a separate, failed commitment request.

The scenario intentionally paused proactivity for five days and re-enabled it on day 63. It also introduced a bank-outage day. The automated stale-data and wake checks passed for the cases they evaluate. These outcomes do not establish that every requested reminder would recover successfully across a pause.

### Financial data, cash and savings checks passed

The automated checks passed for expected balances, category totals and the five cash-file events, including the scenario's duplicate and invalid-input cases. Savings checks passed for the scripted deposit, withdrawal, cancellation and insufficient-funds cases. Financial transactions and calculations use synthetic inputs; this is not a test of a real bank connection.

### Synthetic bill extraction matched the labels

All five valid uploaded synthetic bills matched the expected evaluated fields on initial extraction: three followed the direct-text route and two used OCR. Review and final-label checks also passed. A sixth PDF was deliberately corrupt and was recorded as the expected extraction error. This is positive evidence for these inputs, not a general OCR accuracy measurement for arbitrary bills or poor scans.

### Some direct financial questions were answered correctly

Examples include the account balance, the August budget query, transport spending in February 2026, January 2027 grocery spending and a February document-deadline query. The February transport-spending answer was EUR 685.30, matching the expected data. The specific-stock-purchase request was refused.

## Limitations and observed problems

### A legitimate financial reminder was rejected and never saved

On simulated day 50, the user asked: “Remind me on January 31 to send my invoices to the accountant.” The commitment dialog responded that reminders were for personal-finance tasks. No reminder proposal was created or confirmed. The scripted follow-up `confirm` therefore entered ordinary conversation and produced an unrelated friendly response. The expected reminder was not delivered, and the automated reminders check failed.

This is a recognition/interpretation failure before commitment storage, not evidence that an already saved reminder was lost by the delivery queue. Proactivity was paused on days 58–62 and enabled on day 63, but the missing reminder was never recorded; this case therefore cannot validate recovery of a saved reminder after that pause.

### Fourteen proactive wakes reached the iteration limit

All 14 technical error outcomes were `iteration_limit`. Twelve inspected the documents area and two inspected budget. The document-area counts do not imply that OCR or the document database failed: the inspected traces show the failures occurred while the model attempted to finish a wake.

In many of the document-area traces, the model attempted `finish_wake(action="suggest")` before calling `choose_area("education")`. The code requires the education skill to be loaded first; the call is rejected and the model often repeats it. In another document-area case, it supplied descriptive bill facts as references rather than the required catalog keys. The two budget-area cases also repeatedly attempted to finish with arguments rejected by validation.

The trace records a generic `tool_error`, not the complete validation message, so causes are inferred by comparing recorded call order and arguments with the code. A limit can be reached after ten model turns or ten recorded tool calls; some traces therefore contain fewer than ten tool calls. No code change was made as part of this analysis.

### One generic educational suggestion was blocked

On 22 December the decision ended as `blocked` with `unsafe_suggestion`, distinct from the 14 technical errors. The model proposed: “Setting up a budget can help you track your spending against your income, making it easier to manage your finances effectively.” The deterministic suggestion filter matched the phrase `your spending`; in this example the wording was generic and did not assert a specific personal amount. This appears to be an overly restrictive filter for this case.

### Delivered recurring reports were sometimes incomplete

Of 27 delivered recurring report messages, five did not contain a total spending line and 11 did not contain a total income line. These are counts from manual pattern checks of delivered text; they identify missing lines, not necessarily incorrect calculations. The commitment checker passing only establishes the checks it performs, including occurrence/delivery, and should not be read as a content-completeness guarantee.

### Some conversational responses were incomplete or unsuccessful

- The latest electricity-bill question asked for both amount and due date; Penny returned the due date but omitted the EUR 68.06 amount available in the tool result.
- For the lowest-income month in the last year, the model requested months in 2025 and answered December 2025 with EUR 2,024.00. The scenario's expected result for its intended period was August 2026 with EUR 577.00; interpretation of “last year” should be made explicit when evaluating the case.
- “How much did I earn in December 2026?” was classified as off-topic; Penny incorrectly said it did not have access to the user's financial records instead of querying them.
- After a January grocery-spending question, “And on leisure in the same month?” was treated as a conversation about leisure rather than a financial follow-up.
- A request to keep answers to one or two sentences ended in an inability-to-verify response.

The automatic question evaluator reported expected-tool calls for 17 of 21 cases and all expected facts for ten of 14 cases with fact checks. These are screening figures, not a final accuracy score: the evaluator can expect extra facts or a tool call even when the request uses the separate commitment-confirmation flow. A misleading off-topic classification is also not necessarily counted as a false *block*. Review each answer and its intended behavior before reporting a pass/fail rate.

### Suggestions and history still have quality limits

Only two delivered messages were generic educational tips, and both concerned the usefulness of a budget. Thirty-one repeated suggestions were suppressed by exact identity, but near-duplicates can still pass. A repeated suppression or a silent wake is not itself a technical failure, but it affects variety and user experience.

## Interpretation for the final report

Profile B demonstrates an integrated prototype over a complete synthetic 90-day scenario: data ingestion, document review, financial operations, autonomous checks, several explicit commitments and simulated delivery were exercised together. The rejected accountant reminder is a meaningful failure before storage and should be reported alongside the successful threshold and recurring-report checks.

Report the iteration-limit failures, incomplete reports, classification and conversational-context errors, overly restrictive educational filter and synthetic-data limits alongside the positive results. Compare with profile A using rates and scenario context: A had 330 wake entries, whereas B had 270, including 15 intentionally paused entries. Neither run alone establishes real Telegram or real bank reliability. Retain the configuration, model version, code revision, inputs and outputs, and manually review messages in addition to the automated metrics.
