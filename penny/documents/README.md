# Documents

Lorenzo owns extraction, classification and structured retrieval. Luca and Lorenzo share synthetic documents and JSON labels separately in `simulation/documents/` (ignored by Git). PDF text extraction and the OCR entry points are implemented; parsing, classification and document retrieval remain to be added.

## Extraction and parsing pipeline

`penny.documents.extract_text(path)` extracts text from selectable PDF pages. If a PDF contains no selectable text, it renders the pages and falls back to Tesseract OCR. `penny.documents.extract_text_from_image(path)` applies OCR directly to JPG/PNG images.

OCR requires Tesseract to be installed separately and available on `PATH`. The Python packages provide PDF rendering and the OCR wrapper; they do not include the Tesseract executable.

`penny.documents.detect_document_type(text)` recognizes bills, receipts and invoices using explicit terminology. `penny.documents.extract_fields(text, document_type=None)` returns the extracted document fields (`amount_cents`, `vendor`, dates, category and service type), plus `missing_fields`, `ambiguous_fields` and `needs_confirmation`. Dates written as `DD/MM/YYYY` use the Italian/European convention. Unknown or ambiguous values remain unset for user review; the ingestion layer supplies `document_id`, `source_file`, and persistence metadata.

## Shared service interface

`PennyService(db, account_id, document_pipeline=...)` can receive a document pipeline. The same service handles files for Telegram and the simulator. The pipeline should provide:

- `propose(path, profile_id)`: read the actual uploaded file and return `{"type": "document_proposal", "document_id": "...", "fields": {...}, "needs_confirmation": true}`. `fields` contains extracted values, not the label file. Keep the proposal available for review.
- `confirm(document_id, corrections)`: apply the user's confirmed changes, validate them and save the confirmed document through the shared database service. An empty `corrections` object means approval without changes. Return a structured response or raise an error.

The simulator looks up the final document through `PennyService.get_document(document_id)` after review. The Telegram user-facing confirmation flow is not connected yet; it must call the same `confirm_document` service. Keep the original file and record uncertain or missing fields. A document does not create a bank transaction or change the balance.

The simulation evaluator records extraction errors before review and only passes label values as simulated user corrections when `review: true`. If no pipeline is connected, uploads report that the feature is unavailable. The test suite uses a fake pipeline solely to check this interface; it does not test OCR.

## Proactive reminders

Lorenzo can add a Python event provider with `async collect(context) -> list[dict]`. Return stable `source` and `event_id` values plus JSON-safe `facts`; use the context date and flag stale data when relevant. Register it with the shared scheduler after it is ready. Do not send Telegram messages directly. The document pipeline and reminder logic remain to be implemented.
