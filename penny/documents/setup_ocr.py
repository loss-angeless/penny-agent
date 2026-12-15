from __future__ import annotations

from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from urllib.request import urlopen


LANGUAGES = ("eng", "ita")
TESSDATA_DIR = Path(__file__).resolve().parents[2] / ".tessdata"
TESSDATA_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata/main"


def _download_model(language: str, destination: Path) -> None:
    """Download to a temporary sibling and replace the target only when complete."""
    temporary_path = None
    try:
        with NamedTemporaryFile(
            dir=destination.parent,
            prefix=f".{language}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            with urlopen(f"{TESSDATA_URL}/{language}.traineddata", timeout=60) as response:
                copyfileobj(response, temporary_file)

        if temporary_path.stat().st_size == 0:
            raise RuntimeError(f"Downloaded {language} OCR model is empty")
        temporary_path.replace(destination)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def setup_tessdata(tessdata_dir: Path = TESSDATA_DIR) -> None:
    """Install missing non-empty language models without replacing valid ones."""
    tessdata_dir.mkdir(parents=True, exist_ok=True)
    for language in LANGUAGES:
        model_path = tessdata_dir / f"{language}.traineddata"
        if model_path.is_file() and model_path.stat().st_size > 0:
            print(f"{language} OCR model already installed")
            continue
        print(f"Downloading {language} OCR model...")
        _download_model(language, model_path)
    print(f"OCR language models installed in {tessdata_dir}")


def main() -> None:
    setup_tessdata()


if __name__ == "__main__":
    main()
