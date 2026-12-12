# Document ingestion

Uploaded bills are treated as untrusted input. Extracted fields are proposals
until reviewed and confirmed; a document does not itself move money.

```mermaid
flowchart TD
    FILE([Bill PDF or image]) --> HASH[Check file identity]
    HASH -->|Already confirmed| DUP[Return status]
    HASH -->|Pending| PENDING[Show proposal]
    HASH -->|Previously rejected| REOPEN[Reopen review]
    REOPEN --> PENDING
    HASH -->|New| TYPE{File type}
    TYPE -->|Image| OCR[Tesseract OCR]
    TYPE -->|PDF| PDF[Extract PDF text]
    PDF --> TEXT{Text on every page?}
    TEXT -->|Yes| PARSE[Extract fields]
    TEXT -->|No| OCRPDF[OCR PDF pages]
    OCRPDF --> PARSE
    OCR --> PARSE
    PARSE --> SAVE[Save pending document]
    SAVE --> PENDING
    PENDING --> USER{User review}
    USER -->|Correct fields| EDIT[Check corrections]
    EDIT --> USER
    USER -->|Confirm| CONFIRM[Confirm bill]
    USER -->|Reject| REJECT[Mark rejected]
    CONFIRM --> DB[(Penny database)]
    DB --> TOOLS[Document tools]
    DB --> DEADLINE[Deadline candidates]
    style FILE fill:#dbeafe,stroke:#2563eb,stroke-width:3px,color:#172554
```

## How to read the flow

Start at the blue **Bill PDF or image** node.

1. **Check file identity:** Penny calculates a hash of the file contents and
   checks for an existing document belonging to the same profile. A matching
   filename alone does not mean that two files are identical.
2. **Choose the document path:**
   - **Already confirmed → Return status:** The same file was confirmed before.
     Penny returns its existing status without extracting it again.
   - **Pending → Show proposal:** The file was already processed and its
     proposed fields were saved, but the document has not been confirmed. Penny
     can present the existing proposal for review. In Telegram, if a review is
     already active, the user must finish it before uploading another document.
   - **Previously rejected → Reopen review → Show proposal:** The user cancelled
     a previous review. Uploading the same file again changes the existing
     document back to pending and presents its saved fields without extracting
     the file again. The user can correct, confirm or cancel the review again.
   - **New → File type:** No matching document exists for this profile, so the
     file goes through extraction.
3. **File type:** Images use Tesseract OCR. For PDFs, Penny first extracts the
   available text from each page.
4. **Text on every page?:** If every PDF page has text, continue with that text.
   Otherwise, run OCR on the PDF and use OCR text where extracted text is missing.
5. **Extract fields:** Use rules to propose fields such as vendor, amount, dates
   and category. These values still need review.
6. **Save pending document → Show proposal:** Save the new document and proposed
   fields with pending status, then present the proposal. Saving it does not mean
   that the user has confirmed it.
7. **User review:** The user can correct fields, confirm or cancel.
8. **Check corrections:** Validate each correction and return to the review for
   more changes or a decision.
9. **Confirm bill → Penny database:** On confirmation, validate the fields and
   update the saved document to confirmed. This does not make a payment.
10. **Mark rejected:** If the user cancels, mark the document as rejected. The
    same file can later be uploaded again to reopen the saved proposal.
11. **Document tools / Deadline candidates:** Confirmed documents can be queried
    through document tools. Eligible confirmed bills can also provide deadline
    candidates for the proactive cycle.

The document pipeline supports PDFs and images. Simulation profiles A and B
currently use PDF documents only.

Payment status is stored separately from review status. Paid bills are excluded
from eligible payment-deadline candidates; unknown status must not be presented
as paid or unpaid. Extraction or review errors are returned without assuming
that the document was confirmed.

A new document and its proposed fields are saved as pending before review. If a
previously rejected file is uploaded again, the existing proposal is reopened
without extracting the file again. Confirmation validates and updates the saved
document.
