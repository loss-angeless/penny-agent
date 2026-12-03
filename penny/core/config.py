"""Load and validate configuration, without credentials in YAML."""
from datetime import date, time
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2]

def load_config(path):
    with Path(path).open(encoding="utf-8") as f:
        config = yaml.safe_load(f)
    if not isinstance(config, dict) or config.get("mode") not in ("normal", "simulation"):
        raise ValueError("mode must be normal or simulation")
    if config.get("model", {}).get("provider") != "ollama":
        raise ValueError("supported model provider: ollama")
    paths = config.get("paths", {})
    for key in ("output",):
        if not isinstance(paths.get(key), str) or not paths[key]:
            raise ValueError(f"paths.{key} is required")
    if config["mode"] == "normal":
        proactive = config.get("proactive", {})
        if not isinstance(proactive, dict):
            raise ValueError("proactive must be a mapping")
        daily_time = proactive.get("daily_time", "09:00")
        try:
            if not isinstance(daily_time, str) or len(daily_time) != 5 or daily_time[2] != ":":
                raise ValueError
            parsed = time.fromisoformat(daily_time)
            if parsed.tzinfo is not None:
                raise ValueError
        except ValueError:
            raise ValueError("proactive.daily_time must be HH:MM") from None
        session = config.get("session", {})
        if not isinstance(session, dict):
            raise ValueError("session must be a mapping")
        resume = session.get("resume")
        if resume is not None and (not isinstance(resume, str) or not resume.strip()):
            raise ValueError("session.resume must be a path or null")
    if config["mode"] == "simulation":
        sim = config.get("simulation", {})
        if not isinstance(sim.get("profile"), str) or not sim["profile"]:
            raise ValueError("simulation.profile is required")
        if not isinstance(sim.get("scenario"), str) or not sim["scenario"]:
            raise ValueError("simulation.scenario is required")
        for key in ("duration_days", "history_months"):
            if type(sim.get(key)) is not int or sim[key] <= 0:
                raise ValueError(f"simulation.{key} must be a positive integer")
        try:
            if date.fromisoformat(sim["start_date"]).isoformat() != sim["start_date"]:
                raise ValueError()
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError("simulation.start_date must be YYYY-MM-DD") from exc
    return config

def resolve(path):
    path = Path(path)
    return path if path.is_absolute() else ROOT / path
