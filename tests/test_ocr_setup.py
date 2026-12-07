import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from penny.documents.setup_ocr import _download_model


class OCRSetupTests(unittest.TestCase):
    def test_download_model_writes_model_data(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "eng.traineddata"
            with patch(
                "penny.documents.setup_ocr.urlopen",
                return_value=self._response(b"trained data"),
            ) as urlopen:
                _download_model("eng", destination)

            self.assertEqual(destination.read_bytes(), b"trained data")
            urlopen.assert_called_once_with(
                "https://raw.githubusercontent.com/tesseract-ocr/tessdata/main/eng.traineddata",
                timeout=60,
            )

    @staticmethod
    def _response(content):
        from io import BytesIO

        return BytesIO(content)


if __name__ == "__main__":
    unittest.main()
