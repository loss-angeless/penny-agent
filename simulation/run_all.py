"""One command for the whole A/B model check: documents, both 90-day simulations, checks, scoring and a short summary.

Run from the project root, with Ollama running:

    python -m simulation.run_all

or, to summarise runs that already exist without running anything:

    python -m simulation.run_all --runs output/<run_A> output/<run_B>

The summary is printed and saved as `summary.md` next to the runs (`output/`), with
the detailed question scores in `question_eval.json`.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from simulation import generate_documents
from simulation.check_run import check_run
from simulation.evaluate_questions import QUESTIONS, TRUTH, evaluate, run_profile, summary
from simulation.runner import run

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = {"A": ROOT / "config/simulation_profile_A.yml", "B": ROOT / "config/simulation_profile_B.yml"}


def load_events(run_dir):
    events = json.loads((Path(run_dir) / "events.json").read_text(encoding="utf-8"))
    return events if isinstance(events, list) else events.get("events", [])


def run_lines(run_dir, truth):
    events = load_events(run_dir)
    report = check_run(Path(run_dir), truth)
    uploads = Counter(e.get("extraction_route", "?") for e in events if e["type"] == "upload_document")
    wakes = [e for e in events if e["type"] == "proactive_wake"]
    decisions = Counter((e.get("response") or {}).get("decision") or (e.get("response") or {}).get("status", "?")
                        for e in wakes)
    sent = sum(len(e.get("messages") or []) for e in wakes)
    checks = report["checks"]
    failed = [c["check"] for c in checks if c["status"] == "FAIL"]
    return [
        f"### Profile {report['profile']} — `{Path(run_dir).name}` (days 1-{report['last_day']})",
        f"- Checks against the ground truth: **{sum(c['status'] == 'PASS' for c in checks)}/"
        f"{sum(c['status'] != 'SKIP' for c in checks)} passed**" + (f"; failed: {', '.join(failed)}" if failed else ""),
        f"- Bills uploaded by route: {', '.join(f'{k}: {v}' for k, v in sorted(uploads.items())) or 'none'}",
        f"- Proactive wakes: {len(wakes)} ({', '.join(f'{k}: {v}' for k, v in decisions.most_common())}); "
        f"messages delivered: {sent}",
        f"- Events with errors: {sum('error' in e for e in events)}",
    ]


def write_summary(run_dirs, output_dir):
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))
    rows = evaluate(run_dirs, questions, truth)
    totals = summary(rows)
    lines = ["# Penny simulation summary", ""]
    for run_dir in run_dirs:
        lines += run_lines(run_dir, truth) + [""]
    lines += [
        "### Questions",
        f"- Expected tool called: **{totals['tool_ok']}/{totals['questions']}**",
        f"- Answers with every expected fact: **{totals['all_facts_found']}/{totals['with_facts']}**",
        f"- Guardrail decision as expected: **{totals['guardrail_ok']}/{totals['questions']}**; "
        f"false blocks: **{totals['false_blocks']}/{totals['should_be_allowed']}** questions that should be allowed",
        "",
        "| ID | Profile | Intent | Tool | Facts | Guardrail (expected) | Answer (start) |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        answer = row["answer"].replace("\n", " ").replace("|", "/")[:90]
        facts = f"{row['facts_found']}/{row['facts_total']}" if row["facts_total"] else "-"
        guard = f"{row['guardrail_decision']} ({row['expected_guardrail']})" + (" FALSE BLOCK" if row["false_block"] else "")
        lines.append(f"| {row['id']} | {row['profile']} | {row['intent']} | {'ok' if row['tool_ok'] else 'NO'} "
                     f"| {facts} | {guard} | {answer} |")
    lines += ["", "Automatic first pass: read the answers in `question_eval.json` before reporting numbers."]
    text = "\n".join(lines) + "\n"
    (output_dir / "summary.md").write_text(text, encoding="utf-8")
    (output_dir / "question_eval.json").write_text(
        json.dumps({"summary": totals, "results": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    return text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runs", nargs="+", help="summarise these run folders instead of running")
    args = parser.parse_args(argv)
    if args.runs:
        run_dirs = [Path(path) for path in args.runs]
    else:
        generate_documents.generate()
        run_dirs = []
        for profile_id, config in CONFIGS.items():
            print(f"Running profile {profile_id} (90 days with the model, see the README for the time)...")
            run_dirs.append(Path(run(config)))
    print(write_summary(run_dirs, run_dirs[0].parent))
    print(f"Saved: {run_dirs[0].parent / 'summary.md'}")


if __name__ == "__main__":
    main()
