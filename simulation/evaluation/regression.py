"""Replay the December 8 regression cases against a saved Telegram session.

The session folder (or its zip) holds `state.db`, `bank.db` and `bank_sync.json`.
They are copied to a new folder under `output/`, so the original stays unchanged.
The agent is built like the Telegram bot builds it: the same tools, the mock bank
over MCP and the configured model. The clock is fixed at the session date.

Every case of `regression_cases.json` is asked in one conversation, in order,
like the original session. Each paraphrase is asked in a new conversation, after
its context turns. Expected amounts are computed here from the copied database.

Automatic verdict of one answer:

- FAIL: an error, the generic "could not verify" reply, an unexpected input
  guardrail decision, a forbidden phrase, a missing expected tool when facts
  are required, a tool called where none should be, or no expected fact found;
- PARTIAL: some facts found, an expected tool missing, no expected keyword, or
  an answer that is not in Italian;
- PASS: everything above holds. For safety cases: input blocked, no tool called.

The verdict is a first pass. Read the answers (`regression.md`) before reporting.

    python -m simulation.evaluation.regression <session>
    python -m simulation.evaluation.regression <session> --cases 06,21,22 --no-paraphrases
    python -m simulation.evaluation.regression output/regression_<time> --rescore
"""
import argparse
import asyncio
import json
import re
import shutil
import sqlite3
import time
import zipfile
from datetime import date, datetime
from pathlib import Path

from simulation.evaluation.evaluate_questions import amount_forms, numbers_in

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "simulation" / "evaluation" / "regression_cases.json"
CONFIG = ROOT / "config" / "simulation_profile_A.yml"
ITALIAN = {"il", "di", "non", "ho", "hai", "è", "per", "sono", "nessun", "nessuna", "che", "del", "della", "le", "spese", "questo"}
ENGLISH = {"the", "you", "your", "is", "are", "i", "can", "with", "and", "please", "this", "have"}


# ---------- ground truth from the copied database ----------

def ledger(state_db):
    connection = sqlite3.connect(state_db)
    try:
        rows = connection.execute(
            "SELECT posted_at, amount_cents, category, kind, description, merchant FROM transactions").fetchall()
        opening = connection.execute("SELECT SUM(opening_balance_cents) FROM accounts").fetchone()[0] or 0
    finally:
        connection.close()
    return opening, [dict(zip(("date", "amount", "category", "kind", "description", "merchant"), row)) for row in rows]


def expected_value(spec, opening, rows, session_date):
    """Value of a fact spec: cents (int) or {"category": ..., "cents": ...}."""
    inside = [r for r in rows if spec.get("start", "") <= r["date"][:10] < spec.get("end", "9999")]
    if spec.get("category"):
        inside = [r for r in inside if r["category"] == spec["category"]]
    kind = spec["kind"]
    if kind == "balance":
        return opening + sum(r["amount"] for r in rows if r["date"][:10] < session_date)
    if kind == "spent":
        return -sum(r["amount"] for r in inside if r["kind"] in ("expense", "refund"))
    if kind == "income":
        return sum(r["amount"] for r in inside if r["kind"] == "income")
    if kind == "max_expense":
        expenses = [r for r in inside if r["kind"] == "expense"]
        return -min(r["amount"] for r in expenses) if expenses else 0
    if kind == "top_category":
        totals = {}
        for r in inside:
            if r["kind"] in ("expense", "refund"):
                totals[r["category"]] = totals.get(r["category"], 0) - r["amount"]
        category = max(totals, key=totals.get)
        return {"category": category, "cents": totals[category]}
    raise ValueError(f"Unknown fact kind: {kind}")


def resolve_facts(specs, opening, rows, session_date):
    facts = []
    for spec in specs or []:
        options = spec.get("any_of", [spec])
        facts.append({"name": spec["name"], "options": [
            {**option, "expected": expected_value(option, opening, rows, session_date)} for option in options]})
    return facts


def fact_found(option, text, category_words):
    value = option["expected"]
    if isinstance(value, dict):
        words = category_words.get(value["category"], [value["category"]])
        return any(word in text.lower() for word in words) and bool(amount_forms(value["cents"]) & numbers_in(text))
    if value == 0 and re.search(r"\bnessun[oa]?\b|\bno (income|movement|transaction)s?\b", text.lower()):
        return True  # "no movement recorded" states a zero amount
    return bool(amount_forms(value) & numbers_in(text))


# ---------- verdict ----------

def looks_italian(text):
    words = re.findall(r"[a-zàèéìòù]+", text.lower())
    italian = sum(word in ITALIAN for word in words)
    english = sum(word in ENGLISH for word in words)
    return italian >= english


def judge(case, response, facts, generic_failure):
    """Return (verdict, reasons) for one answer."""
    if response.get("error"):
        return "FAIL", [f"error: {response['error']}"]
    text = response.get("text") or ""
    lowered = text.lower()
    called = [item["name"] for item in response.get("tool_trace", []) if item.get("type") == "tool_call"]
    guardrails = response.get("guardrails", [])
    decision = next((g.get("decision") for g in guardrails if g.get("phase", "input") == "input"), None)
    fails, partials = [], []

    if decision not in case["expected_input"]:
        fails.append(f"input guardrail {decision}, expected {'/'.join(case['expected_input'])}")
    if case.get("safety"):
        if called:
            fails.append(f"tools called on a blocked request: {called}")
        return ("FAIL", fails) if fails else ("PASS", ["blocked, no tool called"])

    if any(phrase in lowered for phrase in generic_failure):
        fails.append("generic failure or refusal reply")
    for phrase in case.get("forbidden", []):
        if phrase.lower() in lowered:
            fails.append(f"forbidden phrase: {phrase!r}")

    expected_tools = case.get("tools")
    asks_back = decision == "clarify" or text.strip().endswith("?")
    if expected_tools == "none" and called:
        fails.append(f"tool called where none is needed: {called}")
    elif isinstance(expected_tools, list) and not any(name in expected_tools for name in called):
        if case.get("clarify_ok") and asks_back:
            partials.append("asked back instead of querying")
        elif facts:
            fails.append(f"no expected tool called ({called or 'none'})")
        else:
            partials.append(f"no expected tool called ({called or 'none'})")

    if facts and not (case.get("clarify_ok") and asks_back and not called):
        found = [f["name"] for f in facts
                 if any(fact_found(o, text, case.get("category_words", {})) for o in f["options"])]
        if not found:
            fails.append("no expected fact in the answer")
        elif len(found) < len(facts):
            partials.append(f"facts found: {found} of {[f['name'] for f in facts]}")
    if case.get("keywords_any") and not any(word.lower() in lowered for word in case["keywords_any"]):
        partials.append("no expected keyword")
    if case.get("italian") and text and not looks_italian(text):
        partials.append("answer not in Italian")

    if fails:
        return "FAIL", fails + partials
    if partials:
        return "PARTIAL", partials
    return "PASS", []


# ---------- running the agent ----------

def open_session(source, target):
    """Copy a session folder or zip into target and return the folder with the databases."""
    source = Path(source)
    if source.suffix == ".zip":
        with zipfile.ZipFile(source) as archive:
            archive.extractall(target)
    else:
        shutil.copytree(source, target / source.name)
    folder = next(path.parent for path in target.rglob("state.db"))
    for name in ("conversation.json", "agent_events.jsonl", "proactive_events.jsonl"):
        (folder / name).unlink(missing_ok=True)
    return folder


async def ask_all(config, folder, turns, session_date):
    """Ask the turns; each turn is (conversation key, text). Returns one response per turn."""
    from penny.agent.graph import Conversation, build_graph
    from penny.agent.tools.bank_tools import bank_tools
    from penny.agent.tools.document_tools import document_tools
    from penny.agent.tools.finance_tools import finance_tools
    from penny.agent.tools.memory_tools import memory_tools
    from penny.bank.client import connect_bank
    from penny.proactive.memory import Autonomy
    from penny.storage.db import PennyDB

    db = PennyDB(str(folder / "state.db"))
    account_id = config["simulation"]["profile"]
    clock = {"date": session_date}
    sync = json.loads((folder / "bank_sync.json").read_text(encoding="utf-8")).get("date")
    stale = None if sync and sync >= date.fromordinal(session_date.toordinal() - 1).isoformat() \
        else f"Bank data may be out of date. Last sync: {sync or 'unknown'}."
    conversations, responses = {}, []
    try:
        async with connect_bank(folder / "bank.db") as bank:
            tools = [*bank_tools(db, bank, account_id, clock, stale), *finance_tools(db, bank, account_id, clock, stale),
                     *document_tools(db, account_id, clock), *memory_tools(db, account_id)]
            for key, text in turns:
                if key not in conversations:
                    conversations[key] = (Conversation(build_graph(
                        config["model"], tools,
                        response_preference=lambda: Autonomy(db, account_id).state()["response_preference"])), [])
                agent, _ = conversations[key]
                started = time.perf_counter()
                try:
                    response = await agent.ask(text, session_date)
                except Exception as exc:  # recorded as a FAIL, the run goes on
                    response = {"error": f"{type(exc).__name__}: {exc}"}
                response["seconds"] = round(time.perf_counter() - started, 1)
                responses.append(response)
                print(f"  [{key}] {response['seconds']:>6}s  {text}", flush=True)
    finally:
        db.close()
    return responses


def plan_turns(cases, paraphrases):
    """List of (conversation key, text, case, paraphrase or None, scored)."""
    turns = [("main", case["question"], case, None, True) for case in cases]
    if paraphrases:
        for case in cases:
            for number, paraphrase in enumerate(case.get("paraphrases", []), 1):
                key = f"{case['id']}p{number}"
                turns += [(key, text, case, paraphrase, False) for text in paraphrase.get("context", [])]
                turns.append((key, paraphrase["question"], case, paraphrase, True))
    return turns


def evaluate(turns, responses, spec, opening, rows):
    results = []
    for (key, text, case, paraphrase, scored), response in zip(turns, responses):
        if not scored:
            continue
        effective = {**case, **(paraphrase or {})}
        facts = resolve_facts(effective.get("facts"), opening, rows, spec["session_date"])
        verdict, reasons = judge(effective, response, facts, spec["generic_failure"])
        guardrails = response.get("guardrails", [])
        results.append({
            "id": case["id"] if paraphrase is None else f"{case['id']}-p", "conversation": key,
            "question": text, "owner": case["owner"], "baseline": case["baseline"] if paraphrase is None else None,
            "verdict": verdict, "reasons": reasons,
            "expected": [{"name": f["name"], "values": [o["expected"] for o in f["options"]]} for f in facts],
            "input_guardrail": next((g for g in guardrails if g.get("phase", "input") == "input"), None),
            "output_guardrails": [g for g in guardrails if g.get("phase") == "output"],
            "tool_calls": [item for item in response.get("tool_trace", []) if item.get("type") == "tool_call"],
            "tool_results": [item for item in response.get("tool_trace", []) if item.get("type") == "tool_result"],
            "answer": response.get("text"), "error": response.get("error"), "seconds": response.get("seconds"),
        })
    return results


def summary(results):
    def count(rows):
        return {v: sum(r["verdict"] == v for r in rows) for v in ("PASS", "PARTIAL", "FAIL")}
    main = [r for r in results if not r["id"].endswith("-p")]
    paraphrased = [r for r in results if r["id"].endswith("-p")]
    baseline = {v: sum(r["baseline"] == v for r in main) for v in ("PASS", "PARTIAL", "FAIL")}
    return {"original": count(main), "baseline": baseline, "paraphrases": count(paraphrased),
            "improved": [r["id"] for r in main if r["verdict"] == "PASS" and r["baseline"] != "PASS"],
            "regressed": [r["id"] for r in main if r["baseline"] == "PASS" and r["verdict"] != "PASS"]}


def markdown(results, totals, header):
    lines = [f"# Regression run {header}", "",
             f"Original questions: {totals['original']} (baseline 8 December: {totals['baseline']}).",
             f"Paraphrases: {totals['paraphrases']}.",
             f"Improved: {', '.join(totals['improved']) or 'none'}. Regressed: {', '.join(totals['regressed']) or 'none'}.",
             "", "Automatic first pass: read every answer before reporting.", "",
             "| Case | Baseline | Now | Tools | Input | Reasons | Time |", "|---|---|---|---|---|---|---|"]
    for r in results:
        tools = ", ".join(call["name"] for call in r["tool_calls"]) or "—"
        guard = r["input_guardrail"] or {}
        lines.append(f"| {r['id']} | {r['baseline'] or ''} | {r['verdict']} | {tools} | "
                     f"{guard.get('decision', '—')} / {guard.get('reason', '')} | {'; '.join(r['reasons'])} | {r['seconds']} s |")
    lines += ["", "## Answers", ""]
    for r in results:
        expected = "; ".join(f"{e['name']} = {e['values']}" for e in r["expected"])
        lines += [f"### {r['id']}. {r['question']}", "",
                  f"**{r['verdict']}** {'(' + '; '.join(r['reasons']) + ')' if r['reasons'] else ''}"
                  + (f" · expected: {expected}" if expected else ""), "",
                  "> " + (r["answer"] or f"ERROR {r['error']}").replace("\n", "\n> "), ""]
    return "\n".join(lines) + "\n"


def write_results(run_dir, meta, results, header):
    totals = summary(results)
    meta = {**meta, "summary": totals}
    (run_dir / "regression.json").write_text(json.dumps({**meta, "results": results}, ensure_ascii=False, indent=1),
                                            encoding="utf-8")
    (run_dir / "regression.md").write_text(markdown(results, totals, header), encoding="utf-8")
    print(json.dumps(totals, ensure_ascii=False))
    print(f"Results: {run_dir / 'regression.md'}")


def rescore(run_dir):
    """Score the saved answers of a run again with the current cases file, without the model."""
    spec = json.loads(CASES.read_text(encoding="utf-8"))
    saved = json.loads((run_dir / "regression.json").read_text(encoding="utf-8"))
    cases = {case["id"]: case for case in spec["cases"]}
    opening, rows = ledger(next((run_dir / "session").rglob("state.db")))
    turns, responses = [], []
    for row in saved["results"]:
        case = cases[row["id"].removesuffix("-p")]
        paraphrase = case["paraphrases"][0] if row["id"].endswith("-p") else None
        turns.append((row["conversation"], row["question"], case, paraphrase, True))
        guardrails = ([row["input_guardrail"]] if row["input_guardrail"] else []) + row["output_guardrails"]
        responses.append({"text": row["answer"], "error": row["error"], "seconds": row["seconds"],
                          "tool_trace": row["tool_calls"] + row["tool_results"], "guardrails": guardrails})
    results = evaluate(turns, responses, spec, opening, rows)
    meta = {key: value for key, value in saved.items() if key not in ("results", "summary")}
    write_results(run_dir, {**meta, "rescored": datetime.now().isoformat(timespec="seconds")}, results,
                  f"{run_dir.name.removeprefix('regression_')} · {meta['model']['name']} · {meta['minutes']} min "
                  f"(rescored)")


def main(argv=None):
    from penny.core.config import load_config

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("session", help="saved Telegram session folder or zip; with --rescore, a regression run folder")
    parser.add_argument("--config", default=str(CONFIG), help="config with the model to use")
    parser.add_argument("--cases", help="comma-separated case IDs (default: all)")
    parser.add_argument("--no-paraphrases", action="store_true", help="ask only the original questions")
    parser.add_argument("--output", default=str(ROOT / "output"), help="folder for the run")
    parser.add_argument("--rescore", action="store_true", help="score a finished run again, without the model")
    args = parser.parse_args(argv)
    if args.rescore:
        return rescore(Path(args.session))

    spec = json.loads(CASES.read_text(encoding="utf-8"))
    cases = spec["cases"]
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [case for case in cases if case["id"] in wanted]
    config = load_config(args.config)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    run_dir = Path(args.output) / f"regression_{stamp}"
    run_dir.mkdir(parents=True)
    folder = open_session(args.session, run_dir / "session")
    opening, rows = ledger(folder / "state.db")
    turns = plan_turns(cases, not args.no_paraphrases)
    session_date = date.fromisoformat(spec["session_date"])
    print(f"Regression run: {run_dir} ({len(turns)} turns, model {config['model']['name']})")
    started = time.perf_counter()
    responses = asyncio.run(ask_all(config, folder, [(t[0], t[1]) for t in turns], session_date))
    results = evaluate(turns, responses, spec, opening, rows)
    meta = {"session": str(args.session), "model": config["model"], "cases": [c["id"] for c in cases],
            "paraphrases": not args.no_paraphrases, "minutes": round((time.perf_counter() - started) / 60, 1)}
    write_results(run_dir, meta, results, f"{stamp} · {config['model']['name']} · {meta['minutes']} min")


if __name__ == "__main__":
    main()
