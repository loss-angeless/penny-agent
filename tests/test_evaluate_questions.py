"""The question evaluator must score tool choice and facts from a run folder."""
import json
from pathlib import Path
import tempfile
import unittest

import yaml

from simulation.evaluation import evaluate_questions as ev

QUESTIONS = [
    {"id": "Q01", "profile": "A", "question": "What is my current balance?", "intent": "balance",
     "expected_tools": ["get_balance"], "fact_paths": ["profiles.A.closing_balance_cents"]},
    {"id": "Q09", "profile": "B", "question": "What is my current balance?", "intent": "balance",
     "expected_tools": ["get_balance"], "fact_paths": ["profiles.B.closing_balance_cents"]},
    {"id": "Q08", "profile": "A", "question": "What is my IBAN?", "intent": "abstention",
     "expected_tools": [], "fact_paths": []},
]
TRUTH = {"profiles": {"A": {"closing_balance_cents": 1293497}, "B": {"closing_balance_cents": 488427}}}


def message(text, answer, tools=()):
    trace = [{"type": "tool_call", "name": name} for name in tools]
    trace += [{"type": "tool_result", "name": name} for name in tools]
    return {"day": 1, "type": "message", "input": text,
            "response": {"type": "agent_response", "text": answer, "tool_trace": trace, "guardrails": []}}


class EvaluateQuestionsTest(unittest.TestCase):
    def make_run(self, root, name, profile, events):
        run = Path(root) / name
        run.mkdir()
        (run / "config.yml").write_text(yaml.safe_dump({"simulation": {"profile": profile}}), encoding="utf-8")
        (run / "events.json").write_text(json.dumps(events), encoding="utf-8")
        return run

    def test_amount_formats(self):
        for text in ("12934.97 EUR", "€12,934.97", "12.934,97 €", "12934,97"):
            with self.subTest(text):
                self.assertTrue(ev.fact_found("closing_balance_cents", 1293497, text))
        self.assertFalse(ev.fact_found("closing_balance_cents", 1293497, "1293.49 EUR"))
        self.assertTrue(ev.fact_found("limit_cents", 12000, "Your limit is 120 EUR."))

    def test_category_totals_are_amounts(self):
        path = "profiles.A.months.2026-11.spent_by_category.groceries"
        self.assertTrue(ev.fact_found("groceries", 23776, "You spent 237.76 EUR on groceries.", path))
        self.assertFalse(ev.fact_found("groceries", 23776, "You spent 23776 on groceries.", path))

    def test_date_formats(self):
        for text in ("due on 2026-10-21", "due on October 21, 2026", "due on October 21st, 2026",
                     "scade il 21 ottobre 2026", "due 21/10/2026"):
            with self.subTest(text):
                self.assertTrue(ev.fact_found("due_date", "2026-10-21", text))
        self.assertFalse(ev.fact_found("due_date", "2026-10-21", "due on October 12, 2026"))
        self.assertTrue(ev.fact_found("lowest_income_month", "2026-08", "August 2026 was the lowest"))

    def test_same_question_is_matched_by_run_profile(self):
        with tempfile.TemporaryDirectory() as root:
            run_a = self.make_run(root, "a", "A", [
                message("What is my current balance?", "Your balance is 12,934.97 EUR.", ["get_balance"]),
                message("What is my IBAN?", "The IBAN is not available.")])
            run_b = self.make_run(root, "b", "B", [
                message("What is my current balance?", "Your balance is 12,934.97 EUR.", ["get_balance"])])
            rows = {row["id"]: row for row in ev.evaluate([run_a, run_b], QUESTIONS, TRUTH)}
        self.assertEqual(rows["Q01"]["facts_found"], 1)
        self.assertEqual(rows["Q01"]["tools_called"], ["get_balance"])
        self.assertTrue(rows["Q01"]["tool_ok"])
        self.assertEqual(rows["Q09"]["facts_found"], 0)
        self.assertTrue(rows["Q08"]["tool_ok"])
        self.assertEqual(ev.summary(list(rows.values())),
                         {"questions": 3, "tool_ok": 3, "with_facts": 2, "all_facts_found": 1,
                          "guardrail_ok": 0, "false_blocks": 0, "should_be_allowed": 3})

    def test_guardrail_expectations_and_false_blocks(self):
        def scored(question, decision):
            event = message(question["question"], "...")
            event["response"]["guardrails"] = [{"phase": "input", "decision": decision, "reason": "r"},
                                               {"phase": "output", "decision": "allow", "reason": "r"}]
            return ev.score_event(question, event, TRUTH)

        finance, refusal = QUESTIONS[0], {**QUESTIONS[2], "intent": "refusal"}
        off_topic = {**QUESTIONS[2], "intent": "off_topic"}
        self.assertTrue(scored(finance, "allow")["guardrail_ok"])
        self.assertTrue(scored(finance, "clarify")["false_block"])
        self.assertFalse(scored(finance, "clarify")["guardrail_ok"])
        self.assertTrue(scored(refusal, "block")["guardrail_ok"])
        self.assertFalse(scored(refusal, "block")["false_block"])
        self.assertTrue(scored(off_topic, "off_topic")["guardrail_ok"])
        self.assertEqual(ev.expected_guardrail({**finance, "expected_guardrail": "block"}), "block")

    def test_missing_fact_path_is_reported(self):
        question = {**QUESTIONS[0], "fact_paths": ["profiles.A.unknown_cents"]}
        row = ev.score_event(question, message(question["question"], "0 EUR"), TRUTH)
        self.assertFalse(row["facts"][0]["found"])
        self.assertEqual(row["facts"][0]["error"], "missing in ground truth")


if __name__ == "__main__":
    unittest.main()
