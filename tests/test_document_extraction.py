import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from penny.documents.ingestion.extract import (
    _configure_tessdata,
    extract_text,
    extract_text_from_image,
)


class DocumentExtractionTests(unittest.TestCase):
    def test_configure_tessdata_uses_project_local_models(self):
        with tempfile.TemporaryDirectory() as directory:
            tessdata_dir = Path(directory) / ".tessdata"
            tessdata_dir.mkdir()
            (tessdata_dir / "eng.traineddata").write_bytes(b"model")
            with patch(
                "penny.documents.ingestion.extract.Path.resolve",
                return_value=Path(directory) / "penny" / "documents" / "ingestion" / "extract.py",
            ):
                with patch.dict(os.environ, {"TESSDATA_PREFIX": "wrong/path"}):
                    _configure_tessdata()
                    self.assertEqual(os.environ["TESSDATA_PREFIX"], str(tessdata_dir))

    def test_extract_text_rejects_missing_pdf(self):
        with self.assertRaises(FileNotFoundError):
            extract_text("missing.pdf")

    def test_extract_text_rejects_non_pdf(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "receipt.png"
            path.write_bytes(b"not an image")
            with self.assertRaises(ValueError):
                extract_text(path)

    def test_extract_text_reads_selectable_pdf_pages(self):
        fake_page_1 = type("Page", (), {"extract_text": lambda self: "Gas Demo\n96.00 EUR"})
        fake_page_2 = type("Page", (), {"extract_text": lambda self: "Due 10/12/2026"})
        fake_reader = type("Reader", (), {"pages": [fake_page_1(), fake_page_2()]})

        fake_pypdf = type("PyPdf", (), {"PdfReader": lambda self, path: fake_reader()})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bill.pdf"
            path.write_bytes(b"%PDF")
            with patch("penny.documents.ingestion.extract.importlib.import_module", return_value=fake_pypdf()):
                text = extract_text(path)

        self.assertIn("Gas Demo", text)
        self.assertIn("96.00 EUR", text)
        self.assertIn("10/12/2026", text)

    def test_extract_text_ocr_fills_scanned_pages_in_mixed_pdf(self):
        fake_page_1 = type("Page", (), {"extract_text": lambda self: "Selectable page"})
        fake_page_2 = type("Page", (), {"extract_text": lambda self: ""})
        fake_reader = type("Reader", (), {"pages": [fake_page_1(), fake_page_2()]})
        fake_pypdf = type("PyPdf", (), {"PdfReader": lambda self, path: fake_reader()})

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mixed.pdf"
            path.write_bytes(b"%PDF")
            with patch(
                "penny.documents.ingestion.extract._extract_pdf_with_ocr",
                return_value=["OCR page", "Scanned page"],
            ):
                with patch("penny.documents.ingestion.extract.importlib.import_module", return_value=fake_pypdf()):
                    text = extract_text(path)

        self.assertIn("Selectable page", text)
        self.assertIn("Scanned page", text)
        self.assertNotIn("OCR page", text)

    def test_extract_text_from_image_rejects_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            extract_text_from_image("missing.jpg")


if __name__ == "__main__":
    unittest.main()
