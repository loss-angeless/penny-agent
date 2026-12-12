# Penny — Giuseppe: Integration, Experiments and Presentation

**Owner:** Giuseppe

**Schedule:** See the [shared calendar](00_Shared_Calendar.md). Team implementation and fixes finish on Thursday evening; Friday is dedicated to final integration review and experiments.

**Before starting:** read the [shared project overview](00_Project_Overview.md), then inspect the relevant code and existing tests. The overview describes the intended behaviour; check what is actually implemented before changing code or claiming a feature works.

## Your responsibility

Own the overall integration of Penny's Telegram interface, Revoloot MCP, shared data and LangGraph agent. The initial centralized proactive loop has already been implemented: it brings together budget, reports, document opportunities and reminders under one schedule. The remaining work is to **check that the integration starts and operates as intended**, not to rebuild it or repeat the exhaustive domain tests assigned to Eugenio.

Own the specific December 8 proactive, grounding and guardrail findings below. Coordinate the remaining financial checks with Eugenio, bill ingestion and payment status with Lorenzo, and 90-day datasets, simulation preparation and report/slide drafts with Luca.

### December 8 findings owned by Giuseppe and Codex

- [ ] Reproduce and correct the 26 error decisions among 30 simulated wakes, including the empty-candidate case; preserve the intended autonomous wake behaviour and document silent decisions.
- [ ] Correct proactive report grounding: compare dates and amounts with candidate facts, prevent internal candidate wording and raw cents in user-facing messages.
- [ ] Investigate the guardrail false positives and `guardrail_unavailable` observed for a response preference and a financial reminder; retest both through the real Telegram bot.
- [ ] Investigate the unsupported balance interpretation added to the Telegram preference response; prevent unsupported financial claims.
- [ ] Recheck the above with the selected local model and synthetic data; record model, configuration, working-tree state, inputs and results.

## 1. Tonight: focused integration smoke test

The goal is a small, observable end-to-end check with the actual local model. Use synthetic data, start with the simplest path and keep evidence; leave detailed financial, guardrail, document and scenario matrices to the owners.

### Setup

- [ ] Inspect the current scheduler, proactive decision graph, tool registration, memory/preferences and Markdown skill files before modifying them.
- [ ] Record the commit or working-tree state, configuration, local model and session output folder used for the check.
- [ ] Start Ollama with the configured model and verify that the model endpoint is available.
- [ ] Start a fresh Penny session with a synthetic Revoloot account; verify the bot and the shared scheduler start without errors.
- [ ] Complete the minimal setup and confirm `/menu`, `/help` and `/proactive` are accessible.

### Wake, agent and tools

- [ ] Check the configured wake frequency and observe that the scheduler starts a wake automatically while Penny is running; use a controlled clock or a short local test configuration if needed instead of waiting for production hours.
- [ ] Confirm from evidence that the actual LLM is invoked during a wake, including a wake with no available candidate.
- [ ] Confirm that the wake enters the shared agent/decision loop and that budget, report and document information use that same integration.
- [ ] Exercise one simple financial question and verify the corresponding tool responds with data for the correct account.
- [ ] Exercise one available document lookup with synthetic data if the document pipeline is ready; otherwise record the limitation for Lorenzo.
- [ ] Inspect the tool call and result for each smoke test; compare a representative amount or date with the underlying data.
- [ ] Verify the agent receives the recent-check history and the saved response preference as context.
- [ ] Save an explicit response-style preference, start a new interaction and check that it is available after a restart.
- [ ] Verify the Markdown skill index is loaded and `read_skill` can retrieve a detailed skill. Check whether the model actually calls it when appropriate; do not treat the mere presence of the files as proof.
- [ ] Check that the input and output guardrail paths are connected to the agent; investigate the December 8 guardrail findings listed above.
- [ ] Check one wake where Penny sends a message and one where it remains silent, using controlled decisions where needed to exercise both paths.
- [ ] Verify the selected facts, decision, delivery result and any error can be found in the session records. If tool calls or skill reads are not observable, record the gap and add the minimum integration tracing needed to verify them.
- [ ] Inspect whether the agent can communicate a useful fact discovered by a tool when no provider candidate exists. The current implementation is candidate-driven; treat this as an open integration check, not as an already verified capability.
- [ ] Verify pausing and resuming `/proactive` affects the shared loop and that a restart does not blindly repeat an already handled event.
- [ ] Record failures, reproduction steps and evidence; fix only the integration issues found and rerun the affected smoke checks.

## 2. Through Thursday: coordinate and prepare the final integration

- [ ] Keep the shared bot, agent, MCP connection and integration interfaces consistent as the team completes its work.
- [ ] Coordinate any issue in financial calculations, proactive behaviour or guardrails with Eugenio.
- [ ] Coordinate bill extraction, OCR and payment-state integration with Lorenzo.
- [ ] Coordinate the two distinct 90-day scenarios, expected results and run instructions with Luca.
- [ ] Check that each teammate pushes their branch and opens a pull request by Thursday evening, as agreed in the calendar.
- [ ] Review the pull requests and integrate the agreed changes; identify conflicts and run the relevant checks after resolving them.
- [ ] Keep a clear list of unresolved issues and identify any that make an experiment unreliable.

## 3. Friday: final review and A/B experiments

- [ ] Join the morning team call and confirm the status of the submitted work, open issues and experiment readiness.
- [ ] Review the integrated code and outputs with Codex; make only the final cleanup or corrections needed before the experiments.
- [ ] Record the exact final commit and configuration used for the runs. If a necessary correction changes the code, record the new version and rerun affected experiments.
- [ ] Confirm that Luca's profile A and B configurations actually cover **90 simulated days** each and contain the required 12-month starting history.
- [ ] Confirm the required inputs, synthetic bill PDFs, labels, model and any document/OCR dependencies are available; record any limitation before starting.
- [ ] Run profile A and profile B in separate, isolated simulation sessions using the agreed real-model configuration.
- [ ] Keep the computer running for as long as needed and monitor both runs for failures, missing inputs or interrupted execution.
- [ ] Save the exact commit, model version, effective configuration, seeds, input files and hashes, output folders, event logs, tool traces and errors for both profiles.
- [ ] Check that each run reaches day 90 and that the bank sync, user events, proactive decisions and document cases are represented in the results.
- [ ] Compare representative financial facts and proactive outcomes with Luca's independently prepared expected results; record errors and uncertainty instead of inventing results.
- [ ] Summarize the observed differences between A and B, failures, limitations and any cases not tested.
- [ ] Share the verified evidence and measurements with Luca for the report and slides.

## 4. Saturday and Sunday: review and presentation preparation

- [ ] Review Luca's report draft against the implemented architecture and the recorded Friday experiment results.
- [ ] Review the slide draft and diagrams, especially the LangGraph loop, tools, MCP bank, proactive cycle and bill-ingestion path.
- [ ] Check that claims, numbers, screenshots and diagrams are supported by evidence; clearly identify limitations and unverified behaviour.
- [ ] Work with the team to revise and finalize the report and slides.
- [ ] Decide whether a short Telegram demonstration video or selected screenshots would best support the presentation and report.
- [ ] If useful, prepare the chosen material with synthetic data and without exposing the bot token, chat ID or private information; verify it represents actual observed behaviour.
- [ ] Read and understand your own code and the overall project, and prepare your part of the speech.

## 5. Monday morning: final team review

- [ ] Review the report, slides and speech together with the team.
- [ ] Agree who presents each part of the two projects and divide the slides.
- [ ] Resolve the final agreed presentation or submission issues and prepare the package for the Monday 14:00 deadline.

## Follow-up: statistical tools

- [ ] Review the professor's requirements and identify useful statistical tools for a later implementation, such as spending averages over comparable periods. Define data requirements and tests before implementation.
