"""Create a run folder and record its input files and terminal output."""
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
import traceback
import uuid
from zoneinfo import ZoneInfo

import yaml


class _Tee:
    """Write Python output to both the terminal and the run log."""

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


def _run_identity(instant):
    """Return a Rome-time folder prefix and explicit local/UTC timestamps."""
    if instant.tzinfo is None:
        raise ValueError("An aware timestamp is required")

    utc = instant.astimezone(timezone.utc)
    local = utc.astimezone(ZoneInfo("Europe/Rome"))

    return local.strftime("%Y-%m-%d_%H-%M-%S"), {
        "started_at_rome": local.isoformat(),
        "started_at_utc": utc.isoformat().replace("+00:00", "Z"),
        "timezone": "Europe/Rome",
    }


class RunOutput:
    def __init__(self, root):
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        prefix, self.metadata = _run_identity(datetime.now(timezone.utc))
        self.path = root / (prefix + "_" + uuid.uuid4().hex[:8])
        self.path.mkdir()
        self.inputs = []

    @contextmanager
    def capture_terminal(self):
        with (self.path / "run.log").open("w", encoding="utf-8", buffering=1) as log:
            with redirect_stdout(_Tee(sys.stdout, log)), redirect_stderr(_Tee(sys.stderr, log)):
                try:
                    yield
                except BaseException:
                    traceback.print_exc()
                    raise

    def prepare(self, config):
        (self.path / "inputs").mkdir()
        (self.path / "metadata.json").write_text(json.dumps(self.metadata, indent=2), encoding="utf-8")
        (self.path / "config.yml").write_text(
            yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )

    def record_input(self, path, label):
        path = Path(path)
        target = self.path / "inputs" / (f"{len(self.inputs):03d}_" + path.name)
        shutil.copyfile(path, target)
        self.inputs.append({
            "role": label,
            "source": str(path),
            "copy": str(target.relative_to(self.path)),
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        })
        return target

    def save_results(self, events):
        (self.path / "inputs.json").write_text(
            json.dumps(self.inputs, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (self.path / "events.json").write_text(
            json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8"
        )
