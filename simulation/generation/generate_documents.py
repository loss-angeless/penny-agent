"""Synthetic bill PDFs with independent labels, for the 90-day A/B scenarios.

Every bill comes from the A/B ledger (`datasets/documents/document_candidates.json`), so its amount
and due date match a posted bank transaction (the bill is paid by direct debit on its due
date). Labels hold the fields the evaluator compares (document_type, service_type, vendor,
amount_cents, issue_date, due_date, category); they are written from the ledger, never
from extraction output.

Two PDF types, balanced within each profile:
- `text`: a PDF with a selectable text layer, readable by a PDF text extractor;
- `ocr`: an image-only scan of the same kind of page, with no text layer, so that the
  pipeline must use OCR. It is a valid one-page PDF, not a standalone image.

Two special cases check error handling with Lorenzo's pipeline:
- A's December water bill has no due-date line (`case: missing_due_date`, label `due_date: null`);
- `B_bill_corrupt.pdf` is a truncated copy of a bill (`case: corrupt`): it must fail visibly.

Run from the project root, after `generate_profiles`:

    python -m simulation.generation.generate_documents

Outputs:
- `simulation/datasets/documents/<profile>/<name>.pdf` and `<name>.labels.json`
  (ignored by Git: regenerate them on every machine);
- `simulation/datasets/documents/documents_manifest.json` (committed): files, routes, upload days,
  labels, linked transactions and hashes.

Text PDFs are written without external libraries and are byte-for-byte reproducible.
Scans need PyMuPDF; their bytes may change with the PyMuPDF version, so tests check them by
content, not by hash. All names, addresses and numbers are fictional.
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import hashlib
import io
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATASET_DIR = ROOT / "simulation" / "datasets" / "documents"
DOCUMENTS_DIR = DATASET_DIR
MANIFEST = DATASET_DIR / "documents_manifest.json"
FOOTER = "Documento sintetico per test - nessun dato reale"
SIM_START = date(2026, 12, 1)
FIRST_DUE_DATE = "2026-10-15"        # bills due before this date are not uploaded
SCAN_DPI = 200
# Extraction route of each profile's bills, in due-date order ("text" or "ocr").
ROUTES = {"A": ["text", "ocr", "text", "ocr", "text", "ocr"], "B": ["text", "ocr", "text", "ocr", "text"]}
# Bills already paid before the simulation are uploaded early; the others a few days after issue.
EARLY_UPLOAD_DAYS = (2, 3)
UPLOAD_DELAY_DAYS = 3
FIRST_TIMELINE_UPLOAD_DAY = 4
MISSING_DUE_DATE = ("A", "water", "2026-12")   # profile, service, due month
CORRUPT = {"profile_id": "B", "source_service": "gas", "upload_day": 75, "keep_bytes": 300}


def day_number(day: date) -> int:
    return (day - SIM_START).days + 1


def it_date(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%d/%m/%Y")


def it_money(cents: int) -> str:
    euros, rest = divmod(cents, 100)
    return f"{euros:,}".replace(",", ".") + f",{rest:02d}"


def labels(doc: dict, due_date: str | None) -> dict:
    return {"document_type": "bill", "service_type": doc["service_type"], "vendor": doc["vendor"],
            "amount_cents": doc["amount_cents"], "issue_date": doc["issue_date"], "due_date": due_date,
            "category": doc["category"]}


# ---------------------------------------------------------------- document text

def bill_lines(doc: dict, with_due_date: bool = True) -> list[str]:
    service = doc["service_type"]
    title, unit, per_unit = {"gas": ("BOLLETTA GAS", "Smc", 120),
                             "electricity": ("BOLLETTA LUCE - energia elettrica", "kWh", 28),
                             "water": ("BOLLETTA ACQUA", "mc", 300)}[service]
    period_end = date.fromisoformat(doc["billing_period_end"]) - timedelta(days=1)  # ledger end is exclusive
    number = doc["transaction_id"].split("_")[-1]
    lines = [
        doc["vendor"],
        f"{title} N. {doc['issue_date'][:4]}-{number}",
        f"Fornitore: {doc['vendor']}",
        f"Cliente: Profilo {doc['profile_id']} (dati fittizi)",
        f"Data emissione: {it_date(doc['issue_date'])}",
        f"Periodo di fatturazione: {it_date(doc['billing_period_start'])} - {period_end.strftime('%d/%m/%Y')}",
        f"Consumo fatturato: {doc['amount_cents'] // per_unit} {unit}",
        f"Totale da pagare: {it_money(doc['amount_cents'])} EUR",
    ]
    if with_due_date:
        lines.append(f"Scadenza: {it_date(doc['due_date'])}")
    return lines + ["Pagamento: addebito diretto sul conto", FOOTER]


# ---------------------------------------------------------------- PDF writers

def _pdf_text(value: str) -> str:
    value.encode("ascii")  # the built-in fonts below are used with plain ASCII only
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text_pdf_bytes(lines: list[str]) -> bytes:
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
    return bytes(out)


def scanned_pdf_bytes(lines: list[str]) -> bytes:
    """Render the text page as a grayscale image and wrap it in a new PDF with no text layer."""
    import pymupdf

    with pymupdf.open(stream=text_pdf_bytes(lines), filetype="pdf") as source:
        image = source[0].get_pixmap(dpi=SCAN_DPI, colorspace=pymupdf.csGRAY).tobytes("png")
    with pymupdf.open() as scan:
        page = scan.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=image)
        scan.set_metadata({})
        return scan.tobytes(garbage=4, deflate=True, no_new_id=True)


def pdf_text(data: bytes) -> str:
    """Text a plain PDF extractor finds, without OCR (the same check the pipeline uses first)."""
    import pypdf

    reader = pypdf.PdfReader(io.BytesIO(data))
    return "\n".join((page.extract_text() or "").strip() for page in reader.pages).strip()


def check_route(name: str, data: bytes, route: str, lines: list[str]) -> None:
    """Text PDFs must expose the bill text; scans must expose none of it."""
    text = pdf_text(data)
    if route == "text" and any(line not in text for line in lines[1:4]):
        raise ValueError(f"{name}: the text layer does not contain the bill text")
    if route == "ocr" and text:
        raise ValueError(f"{name}: a scanned PDF must not have a usable text layer")


# ---------------------------------------------------------------- selection

def select_documents(candidates: list[dict]) -> list[dict]:
    """Per profile: every bill due from mid-October 2026 to the end of the simulation."""
    documents = []
    for profile_id, routes in ROUTES.items():
        bills = sorted((d for d in candidates if d["profile_id"] == profile_id and d["due_date"] >= FIRST_DUE_DATE),
                       key=lambda d: (d["due_date"], d["service_type"]))
        if len(bills) != len(routes):
            raise ValueError(f"Profile {profile_id}: {len(bills)} bills but {len(routes)} routes")
        early = iter(EARLY_UPLOAD_DAYS)
        for doc, route in zip(bills, routes):
            issue = date.fromisoformat(doc["issue_date"])
            if date.fromisoformat(doc["due_date"]) < SIM_START:
                upload_day = next(early)
            else:
                upload_day = max(FIRST_TIMELINE_UPLOAD_DAY, day_number(issue + timedelta(days=UPLOAD_DELAY_DAYS)))
            missing = (profile_id, doc["service_type"], doc["due_date"][:7]) == MISSING_DUE_DATE
            name = f"{profile_id}_{doc['service_type']}_bill_{doc['due_date'][:7]}"
            documents.append({
                "name": name, "profile_id": profile_id, "route": route, "upload_day": upload_day,
                "case": "missing_due_date" if missing else "normal",
                "transaction_id": doc["transaction_id"], "lines": bill_lines(doc, with_due_date=not missing),
                "labels": labels(doc, None if missing else doc["due_date"]),
            })
    if any(d["case"] == "missing_due_date" and d["route"] != "text" for d in documents):
        raise ValueError("The missing-field case must use direct text extraction, to isolate the parser")
    return documents


def build_manifest(documents: list[dict], hashes: dict[str, str]) -> dict:
    return {
        "generated_by": "simulation/generation/generate_documents.py",
        "documents_dir": "simulation/datasets/documents",
        "note": "Bills only. Labels come from the ledger (document_candidates.json), not from extraction. "
                "route=text: selectable text layer; route=ocr: image-only scan; route=invalid: corrupt file. "
                "Scan bytes depend on the PyMuPDF version.",
        "documents": [
            {"file": f"simulation/datasets/documents/{d['profile_id']}/{d['name']}.pdf",
             "labels_file": f"simulation/datasets/documents/{d['profile_id']}/{d['name']}.labels.json",
             "profile_id": d["profile_id"], "route": d["route"], "case": d["case"],
             "upload_day": d["upload_day"], "review": d["case"] != "corrupt",
             "linked_transaction_id": d["transaction_id"], "labels": d["labels"],
             "sha256": hashes[d["name"]] if d["route"] != "ocr" else None}
            for d in sorted(documents, key=lambda d: (d["profile_id"], d["upload_day"], d["name"]))
        ],
    }


def write_document(folder: Path, name: str, data: bytes, document_labels: dict) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.pdf").write_bytes(data)
    (folder / f"{name}.labels.json").write_text(
        json.dumps(document_labels, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return hashlib.sha256(data).hexdigest()


def generate(output_dir: Path = DOCUMENTS_DIR, manifest_path: Path | None = MANIFEST) -> dict:
    candidates = json.loads((DATASET_DIR / "document_candidates.json").read_text(encoding="utf-8"))
    documents = select_documents(candidates)
    hashes = {}
    for doc in documents:
        data = text_pdf_bytes(doc["lines"]) if doc["route"] == "text" else scanned_pdf_bytes(doc["lines"])
        check_route(doc["name"], data, doc["route"], doc["lines"])
        hashes[doc["name"]] = write_document(output_dir / doc["profile_id"], doc["name"], data, doc["labels"])

    # A truncated copy of a text bill: the upload must fail visibly, not produce a document.
    source = next(d for d in documents if d["profile_id"] == CORRUPT["profile_id"] and d["route"] == "text"
                  and d["labels"]["service_type"] == CORRUPT["source_service"])
    corrupt = {**source, "name": f"{CORRUPT['profile_id']}_bill_corrupt", "route": "invalid", "case": "corrupt",
               "upload_day": CORRUPT["upload_day"]}
    data = text_pdf_bytes(source["lines"])[:CORRUPT["keep_bytes"]]
    hashes[corrupt["name"]] = write_document(output_dir / corrupt["profile_id"], corrupt["name"], data,
                                             corrupt["labels"])

    manifest = build_manifest(documents + [corrupt], hashes)
    if manifest_path is not None:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8", newline="\n")
    return manifest


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path, default=DOCUMENTS_DIR, help="folder for documents and labels")
    args = parser.parse_args(argv)
    manifest = generate(args.output)
    routes: dict[str, list[str]] = {}
    for doc in manifest["documents"]:
        routes.setdefault(doc["profile_id"], []).append(doc["route"])
    for profile_id, values in sorted(routes.items()):
        print(f"Profile {profile_id}: " + ", ".join(f"{values.count(r)} {r}" for r in ("text", "ocr", "invalid")
                                                    if r in values))
    print(f"Written {len(manifest['documents'])} documents to {args.output} and {MANIFEST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
