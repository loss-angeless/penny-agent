# Documents

Lorenzo owns extraction, classification and structured retrieval. Luca and Lorenzo share synthetic documents and JSON labels separately in `simulation/documents/` (ignored by Git). PDF text extraction, OCR entry points, parsing, classification and structured query helpers are implemented; the Telegram and agent integrations remain pending.

## Extraction and parsing pipeline

`penny.documents.extract.extract_text(path)` extracts text page by page from PDFs and uses Tesseract OCR for pages without selectable text. `penny.documents.extract.extract_text_from_image(path)` applies OCR directly to images.

The Conda environment installs the Tesseract executable. After activating it, run `python -m penny.documents.setup_ocr` once to download the English and Italian models into the ignored project-local `.tessdata/` directory. The extraction functions use these models automatically, including for scanned PDFs.

To run a real OCR check, generate the synthetic documents with `python -m simulation.generate_documents`, then run:

```powershell
python -c "from penny.documents.extract import extract_text_from_image; print(extract_text_from_image(r'simulation\documents\A\A_gas_bill_previous_scan.png'))"
```

The output should contain readable Italian bill text. This is a live OCR check; the automated extraction tests mock OCR and do not test model accuracy.

`penny.documents.parse.detect_document_type(text)` recognizes bills, receipts and invoices using explicit terminology. `penny.documents.parse.extract_fields(text, document_type=None)` returns the extracted document fields (`amount_cents`, `vendor`, dates, category and service type), plus `missing_fields`, `ambiguous_fields` and `needs_confirmation`. Dates written as `DD/MM/YYYY` use the Italian/European convention. Unknown or ambiguous values remain unset for user review; the ingestion layer supplies `document_id`, `source_file`, and persistence metadata.

Classification and parsing resolve category codes against the active shared vocabulary, supporting both the Italian codes in the project handoff ZIP and the English codes currently used by the application.

## Shared service interface

`PennyService(db, account_id, document_pipeline=...)` can receive a document pipeline. The same service handles files for Telegram and the simulator. The pipeline should provide:

- `propose(path, profile_id)`: read the actual uploaded file and return `{"type": "document_proposal", "document_id": "...", "fields": {...}, "needs_confirmation": true}`. `fields` contains extracted values, not the label file. Keep the proposal available for review.
- `confirm(document_id, corrections)`: apply the user's confirmed changes, validate them and save the confirmed document through the shared database service. An empty `corrections` object means approval without changes. Return a structured response or raise an error.

The simulator looks up the final document through `PennyService.get_document(document_id)` after review. The Telegram user-facing confirmation flow is not connected yet; it must call the same `confirm_document` service. Keep the original file and record uncertain or missing fields. A document does not create a bank transaction or change the balance.

The simulation evaluator records extraction errors before review and only passes label values as simulated user corrections when `review: true`. If no pipeline is connected, uploads report that the feature is unavailable. The test suite uses a fake pipeline solely to check this interface; it does not test OCR.

## Proactive reminders

`DocumentReminderProvider.collect(context)` returns stable, structured candidates for confirmed document deadlines over the next seven days by default. It reuses the shared SQLite database and scheduler event format; it does not send Telegram messages or report missing recurring documents. The provider is not registered with the scheduler yet, and the query helpers are not registered as agent tools.
