"""Create a run folder and record its input files and terminal output."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import uuid

import yaml

from penny.core.session import capture_terminal, run_identity as _run_identity


class RunOutput:
    def __init__(self, root):
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        prefix, self.metadata = _run_identity(datetime.now(timezone.utc))
        self.path = root / (prefix + "_" + uuid.uuid4().hex[:8])
        self.path.mkdir()
        self.inputs = []

    def capture_terminal(self):
        return capture_terminal(self.path / "run.log")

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
