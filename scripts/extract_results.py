"""Extract question-evaluation counts from two saved simulation runs.

    python scripts/extract_results.py --run-a output/RUN_A --run-b output/RUN_B

The output is JSON only. It uses the project's automatic question evaluator:
matching facts are a text-presence check, not a guarantee of correct answers.
Run files are read only and must already contain a completed 90-day run.
"""

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from simulation.evaluation.evaluate_questions import evaluate, summary  # noqa: E402

QUESTIONS = ROOT / "simulation" / "evaluation" / "llm_questions.json"
TRUTH = ROOT / "simulation" / "datasets" / "references" / "expected_results.json"
DEFAULT_OUTPUT = ROOT / "docs" / "raw" / "report" / "assets" / "results_summary.json"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_run(folder, profile):
    config_path, events_path = folder / "config.yml", folder / "events.json"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    spec = config["simulation"]
    if config.get("mode") != "simulation" or spec["profile"] != profile:
        raise ValueError(f"{folder}: expected simulation profile {profile}")
    events = json.loads(events_path.read_text(encoding="utf-8"))
    if isinstance(events, dict):
        events = events["events"]
    days = spec["duration_days"]
    if spec.get("last_day") and spec["last_day"] < days:
        raise ValueError(f"{folder}: simulation was configured to stop early")
    if {e["day"] for e in events if e.get("type") == "day_tick" and "error" not in e} != set(range(1, days + 1)):
        raise ValueError(f"{folder}: missing simulated days")
    if not events or events[-1].get("day") != days or events[-1].get("type") != "proactive_wake":
        raise ValueError(f"{folder}: final scheduled wake is missing")
    return config, events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-a", type=Path, required=True)
    parser.add_argument("--run-b", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    output = args.output.resolve()
    if any(output.is_relative_to(folder.resolve()) for folder in (args.run_a, args.run_b)):
        parser.error("output must be outside both run folders")
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))
    runs = {profile: (folder, *load_run(folder, profile))
            for profile, folder in (("A", args.run_a), ("B", args.run_b))}
    data = {
        "scope": "automatic first-pass question evaluation; manually review answers",
        "definitions": {
            "expected_tool_called": "at least one expected tool called; only agent responses with expected tools",
            "all_facts_found": "all expected fact strings found in answer, not semantic correctness",
            "guardrail_ok": "input decision matches expected decision",
            "false_blocks": "expected allow became block or clarify",
        },
        "sources": {"questions_sha256": sha256(QUESTIONS), "truth_sha256": sha256(TRUTH)},
        "profiles": {},
    }
    for profile, (folder, config, events) in runs.items():
        rows = evaluate([folder], questions, truth)
        expected = [q for q in questions if q["profile"] == profile]
        ids = Counter(row["id"] for row in rows)
        response_types = {(e.get("day"), e.get("input")): (e.get("response") or {}).get("type")
                          for e in events if e.get("type") == "message"}
        for row in rows:
            row["response_type"] = response_types.get((row["day"], row["question"]))
        agent_rows = [row for row in rows if row["response_type"] == "agent_response"]
        tool_rows = [row for row in agent_rows if row["expected_tools"]]
        agent_summary = summary(agent_rows)
        data["profiles"][profile] = {
            "run": str(folder), "events_sha256": sha256(folder / "events.json"),
            "duration_days": config["simulation"]["duration_days"],
            "model": config.get("model"),
            "proactive_deciders": sorted({str(e.get("decider")) for e in events if e.get("type") == "proactive_wake"}),
            "expected_question_ids": len(expected), "matched_events": len(rows),
            "missing_question_ids": [q["id"] for q in expected if q["id"] not in ids],
            "repeated_question_ids": {key: count for key, count in ids.items() if count > 1},
            "question_metrics": {
                "agent_responses": len(agent_rows),
                "other_response_types": dict(Counter(str(row["response_type"]) for row in rows if row not in agent_rows)),
                "expected_tool_called": {"passed": sum(row["tool_ok"] for row in tool_rows), "total": len(tool_rows)},
                "all_facts_found": {"passed": agent_summary["all_facts_found"], "total": agent_summary["with_facts"]},
                "guardrail_ok": {"passed": agent_summary["guardrail_ok"], "total": len(agent_rows)},
                "false_blocks": {"count": agent_summary["false_blocks"], "eligible": agent_summary["should_be_allowed"]},
            },
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved question evaluation: {args.output}")


if __name__ == "__main__":
    main()
