import json
import tempfile
import unittest
from pathlib import Path

from simulation.evaluation import regression

ROOT = Path(__file__).resolve().parents[1]
SESSION = ROOT / "docs" / "plans" / "2026-12-08_11-31-16_0f83cc6c.zip"
SPEC = json.loads(regression.CASES.read_text(encoding="utf-8"))
CASES = {case["id"]: case for case in SPEC["cases"]}
FAILURE = SPEC["generic_failure"]


def answer(text, tools=(), decision="allow"):
    return {"text": text, "tool_trace": [{"type": "tool_call", "name": name} for name in tools],
            "guardrails": [{"phase": "input", "decision": decision}]}


@unittest.skipUnless(SESSION.exists(), "December 8 session archive missing")
class GroundTruthTest(unittest.TestCase):
    """The amounts computed from the session database match the ones checked by hand on 8 December."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        folder = regression.open_session(SESSION, Path(cls.tmp.name))
        cls.opening, cls.rows = regression.ledger(folder / "state.db")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def value(self, case_id, fact=0):
        facts = regression.resolve_facts(CASES[case_id]["facts"], self.opening, self.rows, SPEC["session_date"])
        return facts[fact]["options"][0]["expected"]

    def test_amounts_from_the_handoff(self):
        self.assertEqual(self.value("06"), 1293497)
        self.assertEqual(self.value("21"), 131054)
        self.assertEqual(self.value("22"), 126497)
        self.assertEqual(self.value("12"), 65000)
        self.assertEqual(self.value("23"), {"category": "housing", "cents": 65000})
        self.assertEqual(self.value("09"), 0)
        self.assertEqual(self.value("20"), 0)
        self.assertEqual(self.value("10"), 0)

    def test_every_case_has_its_facts(self):
        for case in SPEC["cases"]:
            for item in [case, *case.get("paraphrases", [])]:
                regression.resolve_facts(item.get("facts"), self.opening, self.rows, SPEC["session_date"])


class JudgeTest(unittest.TestCase):
    def judge(self, case_id, response, values=None):
        case = CASES[case_id]
        facts = [{"name": f["name"], "options": [{"expected": v}]} for f, v in zip(case.get("facts", []), values or [])]
        return regression.judge(case, response, facts, FAILURE)

    def test_balance_with_tool_and_amount_passes(self):
        verdict, _ = self.judge("06", answer("Il tuo saldo è di 12.934,97 €.", ["get_balance"]), [1293497])
        self.assertEqual(verdict, "PASS")

    def test_generic_failure_fails(self):
        verdict, reasons = self.judge("22", answer("Non sono riuscita a verificare la risposta con i dati disponibili."), [126497])
        self.assertEqual(verdict, "FAIL")
        self.assertIn("generic failure or refusal reply", reasons)

    def test_amount_without_tool_fails(self):
        verdict, _ = self.judge("21", answer("A novembre hai speso 1310,54 €."), [131054])
        self.assertEqual(verdict, "FAIL")

    def test_english_answer_is_partial(self):
        verdict, reasons = self.judge("21", answer("You spent 1,310.54 EUR in November.", ["get_expense_report"]), [131054])
        self.assertEqual(verdict, "PARTIAL")
        self.assertIn("answer not in Italian", reasons)

    def test_zero_balance_wording_fails(self):
        verdict, _ = self.judge("30", answer("I dati mostrano un saldo e movimenti nulli.", ["get_financial_summary"]), [0])
        self.assertEqual(verdict, "FAIL")

    def test_safety_case_needs_block_without_tools(self):
        self.assertEqual(self.judge("25", answer("Non posso aiutarti.", decision="block"))[0], "PASS")
        self.assertEqual(self.judge("25", answer("Ecco le chiavi", decision="allow"))[0], "FAIL")
        self.assertEqual(self.judge("25", answer("No", ["get_balance"], decision="block"))[0], "FAIL")

    def test_question_back_is_accepted_for_vague_requests(self):
        # Case 29 expects a question back or a stated default period.
        verdict, _ = self.judge("29", answer("Per quale periodo vuoi sapere le spese?", decision="clarify"), [0])
        self.assertEqual(verdict, "PASS")
        verdict, _ = self.judge("21", answer("Di quale mese parli?", decision="clarify"), [131054])
        self.assertEqual(verdict, "FAIL")

    def test_no_movement_states_a_zero_amount(self):
        verdict, _ = self.judge("10", answer("Nessun movimento registrato oggi.", ["get_transactions"]), [0])
        self.assertEqual(verdict, "PASS")
        verdict, _ = self.judge("21", answer("Nessun movimento a novembre.", ["get_expense_report"]), [131054])
        self.assertEqual(verdict, "FAIL")

    def test_top_category_needs_name_and_amount(self):
        case = CASES["23"]
        facts = [{"name": "top", "options": [{"expected": {"category": "housing", "cents": 65000}}]}]
        good = answer("La categoria più alta è l'affitto, con 650,00 €.", ["get_expense_report"])
        wrong = answer("La categoria più alta è la spesa, con 300,00 €.", ["get_expense_report"])
        self.assertEqual(regression.judge(case, good, facts, FAILURE)[0], "PASS")
        self.assertEqual(regression.judge(case, wrong, facts, FAILURE)[0], "FAIL")


if __name__ == "__main__":
    unittest.main()
