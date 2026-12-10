# Documents

Lorenzo owns extraction, classification and structured retrieval. Luca and Lorenzo share synthetic documents and JSON labels separately in `simulation/documents/` (ignored by Git). The shared pipeline is connected to Telegram, simulation and scoped document tools.

## Extraction and parsing pipeline

`penny.documents.ingestion.extract.extract_text(path)` extracts text page by page from PDFs and uses Tesseract OCR for pages without selectable text. `penny.documents.ingestion.extract.extract_text_from_image(path)` applies OCR directly to images.

The Conda environment installs the Tesseract executable. After activating it, run `python -m penny.documents.setup_ocr` once to download the English and Italian models into the ignored project-local `.tessdata/` directory. The extraction functions use these models automatically, including for scanned PDFs.

To run a real OCR check, generate the synthetic documents with `python -m simulation.generate_documents`, then run:

```powershell
python -c "from penny.documents.ingestion.extract import extract_text_from_image; print(extract_text_from_image(r'simulation\documents\A\A_gas_bill_previous_scan.png'))"
```

The output should contain readable Italian bill text. This is a live OCR check; the automated extraction tests mock OCR and do not test model accuracy.

`penny.documents.ingestion.parse.detect_document_type(text)` recognizes bills, receipts and invoices using explicit terminology. `penny.documents.ingestion.parse.extract_fields(text, document_type=None)` returns the extracted document fields (`amount_cents`, `vendor`, dates, category and service type), plus `missing_fields`, `ambiguous_fields` and `needs_confirmation`. Dates written as `DD/MM/YYYY` use the Italian/European convention. Unknown or ambiguous values remain unset for user review; the ingestion layer supplies `document_id`, `source_file`, and persistence metadata.

Classification and parsing resolve category codes against the active shared vocabulary, supporting both the Italian codes in the project handoff ZIP and the English codes currently used by the application.

## Shared service interface

`PennyService(db, account_id, document_pipeline=...)` receives `DocumentPipeline` in Telegram and the simulator. The pipeline provides:

- `propose(path, profile_id)`: read the actual uploaded file and return `{"type": "document_proposal", "document_id": "...", "fields": {...}, "needs_confirmation": true}`. `fields` contains extracted values, not the label file. Keep the proposal available for review.
- `confirm(document_id, corrections)`: apply the user's confirmed changes, validate them and save the confirmed document through the shared database service. An empty `corrections` object means approval without changes. Return a structured response or raise an error.

The Telegram user can reply `confirm`, `cancel`, or correct a field using `field=value`; for `amount_cents`, enter an amount in EUR such as `amount_cents=96.50`. The draft and review survive session restarts. Confirmed documents are available through the agent's tools. Original files and uncertain or missing values are retained. A document does not create a bank transaction or change the balance.

Confirmed bills have a separate `payment_status` (`unknown`, `unpaid` or `paid`), defaulting to `unknown`. `get_document_info` returns the stored value and can filter by vendor using a case-insensitive partial match. The agent keeps vendor names separate from service types when querying documents. It updates payment status only after a clear, non-question user statement; the original statement is matched against confirmed bills in the active profile, and multiple matches require clarification. The update does not affect transactions or balance. Existing databases receive the column when opened.

The simulation evaluator records extraction errors before review and only passes label values as simulated user corrections when `review: true`. OCR accuracy still requires a separate test with Tesseract and language data installed.

## Proactive reminders

`DocumentReminderProvider.collect(context)` returns structured candidates for confirmed bills due in the next seven days by default and excludes bills marked paid. Unpaid bills may be reminded; unknown status is included as unknown and the proactive policy must ask rather than claim paid or unpaid. The shared proactive cycle decides whether to send a message; `/proactive` configures its schedule and pause. Before delivery, the outbox rechecks bill eligibility; if a combined message contains an obsolete bill alert, it cancels that message and releases the other items for a fresh decision on the next wake. The provider reuses the shared SQLite database and does not send messages directly.
