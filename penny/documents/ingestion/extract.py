from __future__ import annotations

import importlib
import os
from pathlib import Path


def _configure_tessdata() -> None:
    tessdata_dir = Path(__file__).resolve().parents[3] / ".tessdata"
    if any(tessdata_dir.glob("*.traineddata")):
        os.environ["TESSDATA_PREFIX"] = str(tessdata_dir)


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

    _configure_tessdata()
    Image = _optional_module("PIL.Image")
    pytesseract = _optional_module("pytesseract")

    try:
        with Image.open(image_path) as image:
            image.load()
            text = pytesseract.image_to_string(image, lang="ita+eng")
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
        with pdf_path.open("rb") as source:
            reader = pypdf.PdfReader(source)
            pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except Exception as exc:
        raise RuntimeError(f"Could not read PDF '{pdf_path}': {exc}") from exc

    if not any(not page for page in pages):
        return "\n\n".join(pages).strip()

    # Prefer embedded text page by page, using OCR only where it is missing.
    ocr_pages = _extract_pdf_with_ocr(pdf_path)
    if len(ocr_pages) != len(pages):
        raise RuntimeError(f"OCR page count did not match PDF '{pdf_path}'")
    return "\n\n".join(
        text or ocr_text for text, ocr_text in zip(pages, ocr_pages) if text or ocr_text
    ).strip()


def _extract_pdf_with_ocr(pdf_path: Path) -> list[str]:
    """Render each PDF page to an image and recognize its Italian/English text."""
    fitz = _optional_module("pymupdf")
    Image = _optional_module("PIL.Image")
    _configure_tessdata()
    pytesseract = _optional_module("pytesseract")

    try:
        with fitz.open(str(pdf_path)) as document:
            extracted = []
            for page in document:
                pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                with Image.frombytes(
                    "RGB", (pixmap.width, pixmap.height), pixmap.samples
                ) as image:
                    extracted.append(
                        pytesseract.image_to_string(image, lang="ita+eng").strip()
                    )
    except pytesseract.TesseractNotFoundError as exc:
        raise RuntimeError(
            "Tesseract OCR is not installed or is not available on PATH"
        ) from exc
    except Exception as exc:
        raise RuntimeError(
            f"Could not OCR scanned PDF '{pdf_path}': {exc}"
        ) from exc

    return extracted
