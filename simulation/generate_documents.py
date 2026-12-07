"""Synthetic test documents (PDF bills, a receipt, an invoice and one scanned image) with labels.

Every document comes from the A/B ledger, so its amount and dates match a posted
transaction: bills from `datasets/document_candidates.json`, the receipt and the
invoice from one expense each. Labels hold the contract fields of section 5.4
(document_type, service_type, vendor, amount_cents, issue_date, due_date, category);
they are written from the ledger, never from OCR output.

Run from the project root, after `generate_profiles`:

    python -m simulation.generate_documents

Outputs:
- `simulation/documents/<profile>/<name>.pdf|.png` and `<name>.labels.json`
  (ignored by Git: regenerate them on every machine);
- `simulation/datasets/documents_manifest.json` (committed): files, labels,
  linked transactions and PDF hashes.

PDFs are written without external libraries and are byte-for-byte reproducible.
The scanned image needs PyMuPDF (`pip install PyMuPDF`); without it the image is
skipped and the run says so. All names, addresses and numbers are fictional.
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = ROOT / "simulation" / "datasets"
DOCUMENTS_DIR = ROOT / "simulation" / "documents"
MANIFEST = DATASET_DIR / "documents_manifest.json"
FOOTER = "Documento sintetico per test - nessun dato reale"

# Ledger rows used for the non-bill documents.
RECEIPT_TX = "A_TX_0262"
INVOICE_TX = "B_TX_0243"
RECEIPT_ITEMS = [  # name, quantity, unit price in cents: must add up to the ledger amount
    ("Latte intero 1L", 2, 129), ("Pasta di semola 500g", 3, 99), ("Pomodori pelati 400g", 2, 115),
    ("Petto di pollo", 1, 790), ("Parmigiano 300g", 1, 980), ("Frutta e verdura", 1, 1245),
    ("Pane", 1, 260), ("Detersivo piatti", 1, 249), ("Caffe macinato 250g", 1, 395),
    ("Olio extravergine 1L", 1, 745),
]


def it_date(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%d/%m/%Y")


def it_money(cents: int) -> str:
    euros, rest = divmod(cents, 100)
    return f"{euros:,}".replace(",", ".") + f",{rest:02d}"


def labels(document_type, service_type, vendor, amount_cents, issue_date, due_date, category):
    return {"document_type": document_type, "service_type": service_type, "vendor": vendor,
            "amount_cents": amount_cents, "issue_date": issue_date, "due_date": due_date, "category": category}


# ---------------------------------------------------------------- document text

def bill_lines(doc: dict) -> list[str]:
    service = doc["service_type"]
    title, unit, per_unit = {"gas": ("BOLLETTA GAS", "Smc", 120),
                             "electricity": ("BOLLETTA LUCE - energia elettrica", "kWh", 28),
                             "water": ("BOLLETTA ACQUA", "mc", 300)}[service]
    period_end = date.fromisoformat(doc["billing_period_end"]) - timedelta(days=1)  # ledger end is exclusive
    number = doc["transaction_id"].split("_")[-1]
    return [
        doc["vendor"],
        f"{title} N. {doc['issue_date'][:4]}-{number}",
        f"Fornitore: {doc['vendor']}",
        f"Cliente: Profilo {doc['profile_id']} (dati fittizi)",
        f"Data emissione: {it_date(doc['issue_date'])}",
        f"Periodo di fatturazione: {it_date(doc['billing_period_start'])} - {period_end.strftime('%d/%m/%Y')}",
        f"Consumo fatturato: {doc['amount_cents'] // per_unit} {unit}",
        f"Totale da pagare: {it_money(doc['amount_cents'])} EUR",
        f"Scadenza: {it_date(doc['due_date'])}",
        "Pagamento: addebito diretto sul conto",
        FOOTER,
    ]


def receipt_lines(tx: dict) -> list[str]:
    total = sum(quantity * price for _, quantity, price in RECEIPT_ITEMS)
    if total != -tx["amount_cents"]:
        raise ValueError(f"Receipt items add up to {total}, ledger says {-tx['amount_cents']}")
    items = [f"{name} x{quantity}    {it_money(quantity * price)}" for name, quantity, price in RECEIPT_ITEMS]
    return [
        tx["merchant"],
        "Supermercato - Via dei Test 1, Bologna (indirizzo fittizio)",
        "SCONTRINO - DOCUMENTO COMMERCIALE",
        *items,
        f"TOTALE EUR {it_money(total)}",
        "Pagamento: carta",
        f"{it_date(tx['posted_at'])} 18:42",
        FOOTER,
    ]


def invoice_lines(tx: dict) -> list[str]:
    total = -tx["amount_cents"]
    taxable = round(total / 1.22)
    return [
        f"{tx['merchant']} S.r.l.",
        f"FATTURA N. {tx['posted_at'][:4]}/{tx['transaction_id'].split('_')[-1]}",
        f"Fornitore: {tx['merchant']}",
        f"Cliente: Profilo {tx['account_id']} - lavoratore autonomo (dati fittizi)",
        f"Data fattura: {it_date(tx['posted_at'])}",
        "Descrizione: abbonamento mensile software di progettazione",
        f"Imponibile: {it_money(taxable)} EUR",
        f"IVA 22%: {it_money(total - taxable)} EUR",
        f"Totale documento: {it_money(total)} EUR",
        f"Scadenza: {it_date(tx['posted_at'])} - pagata con carta",
        FOOTER,
    ]


# ---------------------------------------------------------------- PDF writer

def _pdf_text(value: str) -> str:
    value.encode("ascii")  # the built-in fonts below are used with plain ASCII only
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path: Path, lines: list[str]) -> bytes:
    """A one-page A4 PDF with selectable text; no timestamps, so the bytes are reproducible."""
    commands = ["BT", "/F2 14 Tf", "50 790 Td", f"({_pdf_text(lines[0])}) Tj", "/F1 11 Tf", "0 -26 Td"]
    for line in lines[1:]:
        commands += [f"({_pdf_text(line)}) Tj", "0 -18 Td"]
    commands.append("ET")
    stream = "\n".join(commands).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return bytes(out)


def write_scan(pdf_path: Path, png_path: Path) -> bool:
    """Render the PDF as a grayscale 150 dpi image with no text layer, like a phone scan."""
    try:
        import pymupdf
    except ImportError:
        return False
    with pymupdf.open(pdf_path) as document:
        pixmap = document[0].get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
        pixmap.save(png_path)
    return True


# ---------------------------------------------------------------- selection

def select_documents(candidates: list[dict], ledgers: dict[str, list[dict]]) -> list[dict]:
    """Per profile: the latest bill of two services, plus one receipt (A) or invoice (B).
    A also gets the previous gas bill as a scanned image, to be reviewed by the user."""
    def bills(profile_id, service):
        return sorted((d for d in candidates if d["profile_id"] == profile_id and d["service_type"] == service),
                      key=lambda d: d["issue_date"])

    def tx(transaction_id):
        profile_id = transaction_id.split("_")[0]
        return next(t for t in ledgers[profile_id] if t["transaction_id"] == transaction_id)

    def bill(doc, name, fmt="pdf", review=False):
        return {"name": name, "profile_id": doc["profile_id"], "format": fmt, "review": review,
                "transaction_id": doc["transaction_id"], "lines": bill_lines(doc),
                "labels": labels("bill", doc["service_type"], doc["vendor"], doc["amount_cents"],
                                 doc["issue_date"], doc["due_date"], doc["category"])}

    receipt, invoice = tx(RECEIPT_TX), tx(INVOICE_TX)
    return [
        bill(bills("A", "gas")[-1], "A_gas_bill_latest"),
        bill(bills("A", "electricity")[-1], "A_electricity_bill_latest"),
        bill(bills("A", "gas")[-2], "A_gas_bill_previous_scan", fmt="png", review=True),
        {"name": "A_grocery_receipt", "profile_id": "A", "format": "pdf", "review": False,
         "transaction_id": receipt["transaction_id"], "lines": receipt_lines(receipt),
         "labels": labels("receipt", None, receipt["merchant"], -receipt["amount_cents"],
                          receipt["posted_at"], None, receipt["category"])},
        bill(bills("B", "electricity")[-1], "B_electricity_bill_latest"),
        bill(bills("B", "gas")[-1], "B_gas_bill_latest"),
        {"name": "B_software_invoice", "profile_id": "B", "format": "pdf", "review": True,
         "transaction_id": invoice["transaction_id"], "lines": invoice_lines(invoice),
         "labels": labels("invoice", None, invoice["merchant"], -invoice["amount_cents"],
                          invoice["posted_at"], invoice["posted_at"], invoice["category"])},
    ]


def build_manifest(documents: list[dict], pdf_hashes: dict[str, str]) -> dict:
    return {
        "generated_by": "simulation/generate_documents.py",
        "documents_dir": "simulation/documents",
        "note": "Labels come from the ledger (document_candidates.json and profile_<X>.json), not from OCR. "
                "PNG files are renders of a PDF without a text layer; their bytes depend on the PyMuPDF version.",
        "documents": [
            {"file": f"simulation/documents/{d['profile_id']}/{d['name']}.{d['format']}",
             "labels_file": f"simulation/documents/{d['profile_id']}/{d['name']}.labels.json",
             "profile_id": d["profile_id"], "format": d["format"], "review": d["review"],
             "linked_transaction_id": d["transaction_id"], "labels": d["labels"],
             "pdf_sha256": pdf_hashes[d["name"]] if d["format"] == "pdf" else None}
            for d in documents
        ],
    }


def generate(output_dir: Path = DOCUMENTS_DIR, manifest_path: Path | None = MANIFEST) -> dict:
    candidates = json.loads((DATASET_DIR / "document_candidates.json").read_text(encoding="utf-8"))
    ledgers = {pid: json.loads((DATASET_DIR / f"profile_{pid}.json").read_text(encoding="utf-8")) for pid in "AB"}
    documents = select_documents(candidates, ledgers)
    pdf_hashes, skipped = {}, []
    for doc in documents:
        folder = output_dir / doc["profile_id"]
        folder.mkdir(parents=True, exist_ok=True)
        pdf_path = folder / f"{doc['name']}.pdf"
        pdf_hashes[doc["name"]] = hashlib.sha256(write_pdf(pdf_path, doc["lines"])).hexdigest()
        if doc["format"] == "png":
            if not write_scan(pdf_path, folder / f"{doc['name']}.png"):
                skipped.append(doc["name"])
            pdf_path.unlink()
        (folder / f"{doc['name']}.labels.json").write_text(
            json.dumps(doc["labels"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    manifest = build_manifest(documents, pdf_hashes)
    if manifest_path is not None:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8", newline="\n")
    if skipped:
        print("PyMuPDF is not installed: scanned images not written for " + ", ".join(skipped))
    return manifest


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path, default=DOCUMENTS_DIR, help="folder for documents and labels")
    args = parser.parse_args(argv)
    manifest = generate(args.output)
    print(f"Written {len(manifest['documents'])} documents to {args.output} and {MANIFEST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
