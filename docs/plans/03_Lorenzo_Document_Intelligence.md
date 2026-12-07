# Penny — Lorenzo Berni’s personal plan

**Agent:** Penny · **Repository:** `penny-agent`

**Role:** Document Intelligence, PDF/OCR Ingestion, Classification, Document Retrieval & Reminders  
**Goal:** Turn documents uploaded through Telegram into **structured information** the agent can retrieve, without a vector database or traditional RAG.

> **Calendar and meetings:** [Shared calendar](00_Shared_Calendar.md). This note separates the **independent prototype**, **dependencies** and **integration**.

## Current handoff

The independent document extraction, parsing, classification, lookup and reminder prototype is implemented. Build document functions and return structured reminder candidates to the shared scheduler; do not send Telegram notifications directly. A candidate has `source`, stable `event_id`, and JSON-safe `facts`. The scheduler and guardrails are already prepared, but no document provider is enabled and the confirmation pipeline remains to be integrated.

## 1. Responsibilities

- [x] Read digital PDFs, scanned PDFs and receipt images, using OCR where needed.
- [x] Detect document types: bill, receipt, invoice; contract only if manageable with structured data.
- [x] Extract the main fields: amount, date, vendor/merchant, due date, period, category and description.
- [ ] Normalize the data and **propose** saving it in SQLite through Giuseppe’s service.
- [x] Prepare **transaction classification** with explicit rules and a fallback for uncertain cases.
- [x] Expose **structured document retrieval** functions for the agent.
- [x] Prepare document deadline checks and reminders.
- [ ] Create synthetic documents consistent with the history Luca generates.

**Do not build:** another MCP server, another LLM agent, a separate permanent database or vector RAG. **Do not automatically change account balances** when a document is uploaded.

## 2. What you can build now in independent Python files

### A. Extraction pipeline — `penny/documents/extract.py`

- [x] Write `extract_text(path)` for PDFs with selectable text.
- [x] Prepare `extract_text_from_image(path)` with OCR for JPG/PNG and scanned PDFs. OCR code is present, but validation is pending because Tesseract is not installed/on `PATH`; verify at least one OCR path.
- [ ] Keep raw text and useful diagnostic information; raw text and contextual errors are available, but page/OCR diagnostics are not yet reported.
- [ ] Test with 2–3 sample PDFs and at least one readable photo; representative sample files have not yet been tested.

### B. Document type and fields — `penny/documents/parse.py`

- [x] `detect_document_type(text)`: start with `bill`, `receipt`, `invoice`, `unknown`.
- [x] `extract_fields(text, document_type)`: return amount, date, due date, payee, period and category when found.
- [x] Mark missing or ambiguous fields as `needs_confirmation`; **do not invent values**.
- [x] Support at least one electricity/gas bill and one realistic receipt or invoice.

Proposed exchange format, to align with Giuseppe:

```json
{
  "document_id": "doc_A_gas_11",
  "document_type": "bill",
  "vendor": "Gas Demo",
  "amount_cents": 9600,
  "issue_date": "2026-11-10",
  "due_date": "2026-12-10",
  "category": "utilities",
  "source_file": "november_gas_bill.pdf",
  "needs_confirmation": false
}
```

A document’s `amount_cents` is the amount **shown on the document**, not a posted bank transaction.

### C. Classification — `penny/documents/classify.py`

- [x] `classify_transaction(description, merchant, known_rules) -> category` using Giuseppe’s shared category vocabulary.
- [x] Use reproducible rules for known merchants and return `other`/`needs_review` for ambiguous cases.
- [x] Allow category corrections without changing amounts or dates.
- [x] Prepare tests for at least 15 transaction descriptions, including two deliberately ambiguous cases.

### D. Document lookup — `penny/documents/queries.py`

- [x] `get_latest_bill(documents, utility_type)`.
- [x] `get_upcoming_document_deadlines(documents, as_of_date, days)`.
- [x] `get_document_info(documents, document_id)` or search by type/vendor.
- [x] Support **factual, structured** questions such as “What was the amount of my latest gas bill?”.

### E. Reminder prototype — `penny/documents/reminders.py`

- [x] Find deadlines within a set number of days and return structured events.
- [x] Avoid duplicate reminders for the same document and due date.
- [x] Missing recurring document checks are optional: they need regular history; do not automatically assume an absent document is an error.

## 3. Work with Luca before integration

Luca will build two profiles (fixed salary / variable income) and the transaction history. To keep documents consistent:

- [ ] Ask Luca for the financial events that need PDFs and receipts.
- [ ] Create a small **document manifest**: `document_id`, profile, month, type, amount, due date and optional linked `transaction_id`.
- [ ] Generate 2–3 documents per profile, preferably bills and at least one receipt, consistent with the bank data.
- [ ] Agree expected values with Luca to check extraction quality.

## 4. After Giuseppe’s base is ready

- [ ] Connect the Telegram file handler to ingestion: upload → extraction → proposed data → user confirmation → persistence.
- [ ] Save to `documents` and `document_fields` through the shared repository, referencing the original file. Do not create a private document table.
- [ ] Expose `get_document_info` / `get_upcoming_document_deadlines` as read-only Python tools registered in Penny; Revoloot is the bank MCP server.
- [ ] Connect the tools to the **single agent loop**, so the model selects them for document and deadline questions.
- [ ] Connect document reminders to the Telegram notification dispatcher; do not create a second independent sending scheduler without coordinating with Eugenio/Giuseppe.
- [ ] For receipts, check for a matching bank transaction. If none exists, **propose** adding one after confirmation; never silently record an expense.

## 5. Acceptance tests

- [ ] Upload a text PDF bill → extract at least amount, vendor and due date correctly.
- [ ] Upload a receipt photo, if OCR is enabled → recover amount and date or ask for corrections.
- [ ] “How much was the latest gas bill?” → structured lookup gives the correct answer and file reference.
- [ ] “Which bills are due in the next seven days?” → correct list.
- [ ] Upload the same PDF again → no second account expense and no unjustified duplicate document.
- [ ] The agent uses a document tool for document questions and does not invent an amount.

## 6. Handoff

- [x] `penny/documents/extract.py`, `parse.py`, `classify.py`, `queries.py`, `reminders.py`.
- [ ] Test documents, manifest and expected results.
- [x] Automated extraction and query tests.
- [ ] Technical note for Luca: supported formats, successful examples, known errors and OCR limits.

**Intentional MVP choice:** the knowledge representation is **structured in SQLite**; retrieval is agentic because the agent chooses tools. Without full-text search we cannot promise reliable answers about free-form clauses or semantic questions on long contracts. If Luca finds this limitation, it belongs in the report.

## 7. Working with Luca's simulation

- [ ] Agree synthetic documents and JSON labels with Luca; share test files separately under `simulation/documents/`.
- [x] Return the actual extracted fields and mark uncertain values. Do not read the labels as extraction output.
- [ ] Provide the proposal, confirmation and correction interface described in `penny/documents/README.md`, so both Telegram and the simulator use the same service.
- [ ] Keep the original result available for evaluation before user corrections, and save confirmed data without changing the account balance.
- [ ] Work with Luca on correct, uncertain and silently incorrect extraction cases.
