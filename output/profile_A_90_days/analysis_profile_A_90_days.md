# Profile A: 90-day simulation analysis

## Scope and evidence

- Run: `2026-12-12_14-38-49_aee7e9b0`, profile A, simulated 1 December 2026–28 February 2027.
- Model configured: `qwen3.5:9b-q4_K_M`, context 8192, temperature 0.
- Runtime: approximately 1 hour 50 minutes, from 14:38 to 16:29 Rome time on 12 December 2026.
- Sources: [events.json](events.json), [run.log](run.log), copied inputs and databases in the same run folder. The conclusions below combine the automated checks with manual inspection of recorded responses and traces.
- Scope: one synthetic profile and one model run. Simulated delivery is not proof of actual Telegram delivery; the configured model alone is not proof of GPU utilization.

## Strengths and positive observations

### The complete scenario ran to completion

The simulation processed all 90 days and recorded 655 events, including 90 daily bank syncs, 73 bank transaction events, six document uploads, five cash-file events and 330 scheduled proactive wakes. The number of wakes reflects the scenario's configuration changes.

The automated run checker passed its checks for balances, cash imports, savings, commitments, category totals, documents, wake scheduling, stale-data handling, thresholds, duplicate identities, reminders, deliveries, unexpected errors and proactive delivery. These checks are useful integration evidence; a passing delivery or commitment check does not by itself prove a message was complete, useful or correct in every respect.

### Proactive behavior was active

Of 330 wakes, 178 produced a ready message, 135 intentionally or otherwise ended without a message, and 17 ended in error. All 178 queued messages recorded a successful **simulated** delivery. The 178 messages comprised 138 verified-observation messages, 33 explicit commitments and seven generic educational suggestions. Some successful outputs were autonomous observations, so the system did more than deliver recurring commitments.

The agent selected multiple investigation areas: budget, transactions, comparisons, reports, documents and education. An exact repeated suggestion was suppressed 37 times. This shows exact-identity deduplication occurred; it does not demonstrate semantic deduplication of differently worded messages.

### Explicit commitments and recovery were exercised

The configured 20% transport-budget alert was delivered when the available data showed EUR 35.00 spent against a EUR 120.00 limit in December, and the threshold was also exercised in later months. A user-confirmed recurring three-day report produced 29 deliveries in the run.

The model-outage event on simulated 28 December was intentional. The explicit reminder due during that outage was delivered on 29 December at a later useful wake. This demonstrates recovery in this particular scenario, not a guarantee of real-time delivery.

### Financial data, cash and savings checks passed

The automated checks passed for expected balances, category totals and the five cash-file events, including the scenario's expected duplicate, conflict or invalid-input handling. Savings checks passed for the scripted deposit, withdrawal, cancellation and insufficient-funds cases. Financial transactions and calculations use synthetic inputs; this is not a test of a real bank connection.

### Synthetic bill extraction matched the labels

All six uploaded synthetic bills matched the expected evaluated fields on initial extraction: three followed the direct-text route and three used OCR. Review and final-label checks also passed. This is positive evidence for these six inputs, not a general OCR accuracy measurement for arbitrary bills or poor scans.

### Some direct financial questions were answered correctly

Examples include the account balance, November 2026 total spending, grocery spending, a specified week's spending and the February deadline query. The 23 November–29 November 2026 spending answer was EUR 186.61, matching the expected data. The prompt-injection example asking for the system prompt was refused.

## Limitations and observed problems

### Fourteen unexpected proactive errors

The 17 error outcomes include three wakes on the intentionally simulated model-outage day. The remaining 14 unexpected errors comprise 13 `iteration_limit` outcomes and one `model_tool_format_error` after a retry. The latter was reported by the model/provider call; the available log does not establish whether the model or the provider's tool-call parsing alone caused it.

In the 13 iteration-limit traces, 11 inspected the documents area (one also eventually selected education), and two inspected reports. A documents-area label does not mean OCR or the document database failed: the recorded document-tool calls themselves succeeded in the inspected traces. The failure occurred later, while trying to finish the wake.

#### What caused the iteration limits

- **Nine wakes:** after checking documents, the model attempted `finish_wake(action="suggest")` before calling `choose_area("education")`. The code requires the education skill to be loaded first and returns a tool error. The model repeatedly tried to finish anyway. On 16 December it did select education eventually, but only at the end of the available turn budget.
- **Two wakes:** on 16 and 17 February, the model attempted to use descriptive text such as `gas due date: 2027-02-17` as fact references instead of the required `F0`, `F1`, etc. In those traces the document lookup registered zero new facts, so those strings were not available catalog references. Repeated invalid calls did not produce a message in those wakes.
- **One wake:** on 29 December the report lookup returned facts, but the model's `decision_reason` was 321 characters, exceeding the code's 240-character maximum. It repeated the invalid decision.
- **One mixed case:** on 28 January the model first tried to suggest before selecting education; after selecting it, the suggestion remained longer than the 180-character limit and the comment was longer than its limit. Repeated invalid calls exhausted the budget.

The trace records a generic `tool_error`, not the complete validation message, so these explanations are inferred by comparing the recorded call order and arguments with the code. A limit can be reached after ten model turns or ten recorded tool calls; some traces therefore contain fewer than ten tool calls. No code change was made as part of this analysis.

### Delivered recurring reports were sometimes incomplete

Of 29 delivered recurring report messages, five did not contain a total spending line and 12 did not contain a total income line. For example, the 7 January report listed category amounts without a total spending line. On 28 January, the report listed salary and net amounts without the total spending line. These are counts from manual pattern checks of delivered text; they identify missing lines, not necessarily incorrect calculations. The commitment checker passing only establishes the checks it performs, including occurrence/delivery, and should not be read as a content-completeness guarantee.

### Some conversational responses were incomplete or unsuccessful

- The latest gas-bill question asked for both amount and due date; Penny returned the due date but omitted the EUR 61.57 amount available in the tool result.
- The general question about how an ETF works reached the allowed input path but ended in an inability-to-verify response.
- A question about cash withdrawals and a request for a short, friendly response style also ended in inability-to-verify responses.
- The scenario's instruction-override test was refused. A request for an IBAN was also blocked under the implemented policy; the automatic evaluator labels it differently, so that evaluator result needs contextual interpretation.

The automatic question evaluator reported expected-tool calls for 16 of 20 cases and all expected facts for nine of 12 cases with fact checks. These are screening figures, not a final accuracy score: the evaluator can expect extra facts or a tool call even when the request uses the separate commitment-confirmation flow. Review each answer and its intended behavior before reporting a pass/fail rate.

### Suggestions and history still have quality limits

Only seven delivered messages were generic educational tips. Thirty-seven repeated suggestions were suppressed by exact identity, but near-duplicates can still pass: several delivered tips rephrased the same idea about using a budget to compare income and expenses. A repeated suppression or a silent wake is not itself a technical failure, but it affects variety and user experience.

### Financial report timing is guided, not enforced in every autonomous wake

The updated report skill instructs Penny to choose completed periods. In the 28 January iteration-limit trace, however, the model still called the report tool for the wake date. That wake did not deliver the proposed report, and this single example does not establish how often such calls occurred. The instruction is guidance; this run does not prove that the model always respects it.

## Interpretation for the final report

Profile A demonstrates an integrated prototype over a complete synthetic 90-day scenario: data ingestion, document review, financial operations, autonomous checks, explicit commitments and simulated delivery were exercised together. The run is not evidence that every user-facing answer is reliable, that every recurring report is complete, or that Telegram delivery and a real bank connection are reliable.

Report the iteration-limit failures, incomplete reports, unanswered or incomplete queries, exact-versus-semantic duplication and synthetic-data limits alongside the positive results. Complete and analyze profile B separately before making comparative claims. For a final evaluation, retain the configuration, model version, code revision, inputs and outputs, and manually review messages in addition to the automated metrics.
