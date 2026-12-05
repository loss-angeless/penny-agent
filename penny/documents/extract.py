from __future__ import annotations

import importlib
from pathlib import Path


def _optional_module(name: str):
    try:
        return importlib.import_module(name)
    except ImportError as exc:
        raise RuntimeError(
            f"Optional document dependency '{name}' is not installed"
        ) from exc


def extract_text_from_image(path: str | Path) -> str:
    """Extract text from an image with Tesseract OCR."""
    image_path = Path(path)
    if not image_path.is_file():
        raise FileNotFoundError(f"Image not found: {image_path}")

    Image = _optional_module("PIL.Image")
    pytesseract = _optional_module("pytesseract")

    try:
        image = Image.open(image_path)
        image.load()
        text = pytesseract.image_to_string(image)
    except pytesseract.TesseractNotFoundError as exc:
        raise RuntimeError(
            "Tesseract OCR is not installed or is not available on PATH"
        ) from exc
    except Exception as exc:
        raise RuntimeError(f"Could not OCR image '{image_path}': {exc}") from exc

    return "\n".join(line.strip() for line in text.splitlines()).strip()


def extract_text(path: str | Path) -> str:
    """Extract text from a selectable PDF or fall back to OCR for scanned PDFs."""
    pdf_path = Path(path)
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")
    if pdf_path.suffix.lower() != ".pdf":
        raise ValueError("extract_text only supports PDF files")

    pypdf = _optional_module("pypdf")
    try:
        reader = pypdf.PdfReader(str(pdf_path))
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except Exception as exc:
        raise RuntimeError(f"Could not read PDF '{pdf_path}': {exc}") from exc

    text = "\n\n".join(page for page in pages if page).strip()
    if text:
        return text

    return _extract_pdf_with_ocr(pdf_path)


def _extract_pdf_with_ocr(pdf_path: Path) -> str:
    fitz = _optional_module("pymupdf")
    Image = _optional_module("PIL.Image")
    pytesseract = _optional_module("pytesseract")

    try:
        document = fitz.open(str(pdf_path))
        extracted = []
        for page_number, page in enumerate(document):
            pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            extracted.append(pytesseract.image_to_string(image).strip())
        document.close()
    except Exception as exc:
        raise RuntimeError(
            f"Could not OCR scanned PDF '{pdf_path}': {exc}"
        ) from exc

    return "\n\n".join(page for page in extracted if page).strip()
