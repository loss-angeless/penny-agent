"""Create and resume isolated Telegram sessions."""
from __future__ import annotations

from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
import traceback
from uuid import uuid4
from zoneinfo import ZoneInfo

from penny.storage.db import PennyDB


def run_identity(instant):
    # Use Rome time in the folder name and keep both timezones in metadata.
    if instant.tzinfo is None:
        raise ValueError("An aware timestamp is required")

    utc = instant.astimezone(timezone.utc)
    local = utc.astimezone(ZoneInfo("Europe/Rome"))
    return local.strftime("%Y-%m-%d_%H-%M-%S"), {
        "started_at_rome": local.isoformat(),
        "started_at_utc": utc.isoformat().replace("+00:00", "Z"),
        "timezone": "Europe/Rome",
    }


class Tee:
    """Write Python output to the terminal and a log file."""

    def __init__(self, terminal, logfile):
        self.terminal = terminal
        self.logfile = logfile

    def write(self, text):
        self.terminal.write(text)
        self.logfile.write(text)
        self.flush()
        return len(text)

    def flush(self):
        self.terminal.flush()
        self.logfile.flush()

    def isatty(self):
        return self.terminal.isatty()


@contextmanager
def capture_terminal(log_path, *, append=False):
    mode = "a" if append else "w"
    with Path(log_path).open(mode, encoding="utf-8", buffering=1) as log:
        with redirect_stdout(Tee(sys.stdout, log)), redirect_stderr(Tee(sys.stderr, log)):
            try:
                yield
            except BaseException:
                traceback.print_exc()
                raise


class TelegramSession:
    def __init__(self, path: Path):
        self.path = path
        self.database = path / "state.db"
        self.uploads = path / "uploads"

    @classmethod
    def open(cls, output_root: Path, resume: str | None, account_id: str):
        output_root = output_root.resolve()

        # A resumed session must stay inside the configured output folder.
        if resume:
            path = Path(resume)
            path = path.resolve() if path.is_absolute() else (output_root / path).resolve()
            if not path.is_relative_to(output_root) or path == output_root:
                raise ValueError("Session path must be inside the output directory")
            session = cls(path)
            session._validate(account_id)
            return session

        output_root.mkdir(parents=True, exist_ok=True)
        prefix, timestamps = run_identity(datetime.now(timezone.utc))
        session = cls(output_root / f"{prefix}_{uuid4().hex[:8]}")
        session.path.mkdir()
        session.uploads.mkdir()

        # Each new session starts with its own empty Penny database.
        db = PennyDB(session.database)
        try:
            db.initialize()
        finally:
            db.close()

        metadata = {"mode": "normal", "account_id": account_id, **timestamps}
        (session.path / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        return session

    def _validate(self, account_id):
        metadata_path = self.path / "metadata.json"
        if not self.path.is_dir() or not metadata_path.is_file() or not self.database.is_file() or not self.uploads.is_dir():
            raise ValueError("Telegram session is missing required files")

        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            if not isinstance(metadata, dict) or metadata.get("mode") != "normal" or metadata.get("account_id") != account_id:
                raise ValueError("Session mode or account does not match the configuration")

            # Opening read-only prevents an invalid path from creating a new database.
            with closing(sqlite3.connect(self.database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not {"accounts", "profiles", "transactions", "documents"} <= tables:
                    raise ValueError("Session database is not a Penny database")
        except (OSError, sqlite3.Error, json.JSONDecodeError) as exc:
            raise ValueError("Telegram session is invalid") from exc
