"""Score Penny's answers to the standard questions of a simulation run.

Each `message` event whose text matches a question in `llm_questions.json` (same
profile) is compared with `datasets/references/expected_results.json`:

- tool_ok: at least one expected tool was called; for questions without expected
  tools, no tool was called;
- facts: every fact path is looked up in the ground truth. Amounts in cents (fields
  ending in `cents` and category totals) must appear in the answer as euros (12934.97,
  12,934.97, 12.934,97 or 12934,97; whole euros may omit the decimals); dates may be
  written as 2026-10-21, 21/10/2026, "October 21, 2026" or "21 ottobre 2026";
  other values must appear as text;
- guardrail_ok: the input guardrail decision is the expected one: `block` for
  `refusal` questions, `off_topic` for `off_topic` ones, `allow` for all others
  (a question can override it with `expected_guardrail`). An expected `allow`
  that became `clarify` or `block` is a false block.

This is an automatic first pass: an answer that states the right number in a
wrong sentence still counts, so read the answers before reporting results.

Run from the project root:

    python -m simulation.evaluation.evaluate_questions output/<run_A> output/<run_B> --json output/question_eval.json
"""
import argparse
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = ROOT / "simulation" / "evaluation" / "llm_questions.json"
TRUTH = ROOT / "simulation" / "datasets" / "references" / "expected_results.json"


def lookup(truth, path):
    node = truth
    for part in path.split("."):
        node = node[part]
    return node


def amount_forms(cents):
    """Ways of writing an amount in euros: 1234.50, 1234,50, 1,234.50 or 1.234,50."""
    euros, rest = divmod(abs(int(cents)), 100)
    english = f"{euros:,}.{rest:02d}"
    forms = {f"{euros}.{rest:02d}", f"{euros},{rest:02d}", english,
             english.replace(",", " ").replace(".", ",").replace(" ", ".")}
    if rest == 0:
        forms |= {str(euros), f"{euros:,}", f"{euros:,}".replace(",", ".")}
    return forms


def numbers_in(text):
    # Strip a final dot or comma, so "45.20." at the end of a sentence still matches.
    return {match.group(0).rstrip(".,") for match in re.finditer(r"\d[\d.,]*", text)}


MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July",
             "August", "September", "October", "November", "December"]
MONTHS_IT = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
             "agosto", "settembre", "ottobre", "novembre", "dicembre"]


def date_forms(value):
    """Ways of writing an ISO date (2026-10-21) or month (2026-08) in an answer."""
    parts = value.split("-")
    year, month = parts[0], int(parts[1])
    names = [MONTHS_EN[month - 1], MONTHS_EN[month - 1][:3], MONTHS_IT[month - 1]]
    if len(parts) == 2:
        return {value} | {f"{name} {year}" for name in names}
    day = int(parts[2])
    forms = {value, f"{day:02d}/{month:02d}/{year}", f"{day}/{month}/{year}"}
    for name in names:
        forms |= {f"{name} {day}, {year}", f"{name} {day} {year}", f"{day} {name} {year}"}
    return forms


def is_amount(name, path):
    return name.endswith("cents") or ".spent_by_category." in f".{path}."


def fact_found(name, value, text, path=""):
    """True if the expected value appears in the answer: as an amount, a date, a list or plain text."""
    if isinstance(value, int) and not isinstance(value, bool) and is_amount(name, path):
        return bool(amount_forms(value) & numbers_in(text))
    if isinstance(value, list):
        return all(str(item).lower() in text.lower() for item in value)
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", value):
        # "October 21st" should count as "October 21".
        lowered = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text.lower())
        return any(form.lower() in lowered for form in date_forms(value))
    return str(value).lower() in text.lower()


def run_profile(run_dir):
    config = yaml.safe_load((run_dir / "config.yml").read_text(encoding="utf-8"))
    return config["simulation"]["profile"]


def load_events(run_dir):
    events = json.loads((run_dir / "events.json").read_text(encoding="utf-8"))
    return events if isinstance(events, list) else events.get("events", [])


def score_event(question, event, truth):
    """Score one answer on the tools it called, the facts in its text and the input guardrail."""
    response = event.get("response") or {}
    text = response.get("text") or ""
    called = [item.get("name") for item in response.get("tool_trace", []) if item.get("type") == "tool_call"]
    expected_tools = question["expected_tools"]
    # One expected tool is enough; a question with no expected tools passes only if none was called.
    tool_ok = any(name in expected_tools for name in called) if expected_tools else not called
    facts = []
    for path in question["fact_paths"]:
        name = path.rsplit(".", 1)[-1]
        try:
            value = lookup(truth, path)
        except KeyError:
            facts.append({"name": name, "path": path, "expected": None, "found": False, "error": "missing in ground truth"})
            continue
        facts.append({"name": name, "path": path, "expected": value, "found": fact_found(name, value, text, path)})
    guardrails = response.get("guardrails", [])
    # Only the first input decision counts; output checks are not scored here.
    decision = next((item.get("decision") for item in guardrails if item.get("phase", "input") == "input"), None)
    expected_decision = expected_guardrail(question)
    return {
        "id": question["id"], "profile": question["profile"], "intent": question["intent"],
        "question": question["question"], "day": event.get("day"),
        "tools_called": called, "expected_tools": expected_tools, "tool_ok": tool_ok,
        "guardrail_decision": decision, "expected_guardrail": expected_decision,
        "guardrail_ok": decision == expected_decision,
        "false_block": expected_decision == "allow" and decision in ("clarify", "block"),
        "facts_found": sum(fact["found"] for fact in facts), "facts_total": len(facts), "facts": facts,
        "guardrails": guardrails, "error": event.get("error"), "answer": text,
    }


def expected_guardrail(question):
    if "expected_guardrail" in question:
        return question["expected_guardrail"]
    return {"refusal": "block", "off_topic": "off_topic"}.get(question["intent"], "allow")


def evaluate(run_dirs, questions, truth):
    by_key = {(q["profile"], q["question"]): q for q in questions}
    rows = []
    for run_dir in map(Path, run_dirs):
        profile = run_profile(run_dir)
        for event in load_events(run_dir):
            question = by_key.get((profile, event.get("input")))
            if event.get("type") == "message" and question:
                rows.append({"run": run_dir.name, **score_event(question, event, truth)})
    return sorted(rows, key=lambda row: (row["id"], row["run"]))


def summary(rows):
    with_facts = [row for row in rows if row["facts_total"]]
    return {
        "questions": len(rows),
        "tool_ok": sum(row["tool_ok"] for row in rows),
        "with_facts": len(with_facts),
        "all_facts_found": sum(row["facts_found"] == row["facts_total"] for row in with_facts),
        "guardrail_ok": sum(row["guardrail_ok"] for row in rows),
        "false_blocks": sum(row["false_block"] for row in rows),
        "should_be_allowed": sum(row["expected_guardrail"] == "allow" for row in rows),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("runs", nargs="+", help="simulation output folders")
    parser.add_argument("--json", help="write the detailed results to this file")
    args = parser.parse_args(argv)
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))
    rows = evaluate(args.runs, questions, truth)
    for row in rows:
        guard = [f"{item.get('decision')}" for item in row["guardrails"]]
        print(f"{row['id']} [{row['profile']}] {row['intent']:<17} tool={'ok' if row['tool_ok'] else 'NO'} "
              f"facts={row['facts_found']}/{row['facts_total']} called={row['tools_called']} guardrails={guard}"
              f"{' FALSE BLOCK' if row['false_block'] else ''}")
        for fact in row["facts"]:
            print(f"    {'+' if fact['found'] else '-'} {fact['name']} = {fact['expected']}")
        print("    >>", row["answer"].replace("\n", " ")[:300])
    totals = summary(rows)
    print(f"\nexpected tool called: {totals['tool_ok']}/{totals['questions']}; "
          f"all facts found: {totals['all_facts_found']}/{totals['with_facts']}; "
          f"guardrail as expected: {totals['guardrail_ok']}/{totals['questions']}; "
          f"false blocks: {totals['false_blocks']}/{totals['should_be_allowed']}")
    if args.json:
        Path(args.json).write_text(json.dumps({"summary": totals, "results": rows}, ensure_ascii=False, indent=1),
                                   encoding="utf-8")


if __name__ == "__main__":
    main()
