"""The reference calculation must match the hand-worked edge cases in penny/simulation/edge_cases.json."""
import json
from pathlib import Path
import unittest

from penny.simulation import reference_outputs as ref

ROOT = Path(__file__).resolve().parents[1]
EDGE = json.loads((ROOT / "penny/simulation/edge_cases.json").read_text(encoding="utf-8"))
CASES = {case["id"]: case for case in EDGE["cases"]}


def rows(case):
    return [{**EDGE["row_defaults"], **row} for row in case["input"]["transactions"]]


class ReferenceOutputsTest(unittest.TestCase):
    def test_summarize_cases(self):
        for case in (c for c in EDGE["cases"] if c["function"] == "summarize"):
            with self.subTest(case["id"]):
                result = ref.summarize(rows(case), case["input"]["start"], case["input"]["end"])
                for key, expected in case["expected"].items():
                    self.assertEqual(result[key], expected, key)

    def test_balance(self):
        case = CASES["EC08_contract_fixture_balance"]
        items = [{"posted_at": "2026-11-01", "amount_cents": a} for a in case["input"]["amounts_cents"]]
        self.assertEqual(ref.balance(case["input"]["opening_balance_cents"], items), case["expected"]["balance_cents"])

    def test_import_dedup(self):
        case = CASES["EC09_double_import"]
        existing = set()
        results = [ref.simulate_import(existing, [{"account_id": "T", "external_id": e} for e in batch])
                   for batch in case["input"]["batches"]]
        self.assertEqual(results, case["expected"]["results"])

    def test_budget_levels(self):
        for case_id in ("EC10_budget_thresholds", "EC11_refund_lowers_budget_use"):
            with self.subTest(case_id):
                case, i = CASES[case_id], CASES[case_id]["input"]
                entries = [ref.budget_entry(s, i["limit_cents"], i["warning_pct"], i["critical_pct"])
                           for s in i["spent_values"]]
                self.assertEqual([e["level"] for e in entries], case["expected"]["levels"])
                self.assertEqual([e["thresholds_reached"] for e in entries], case["expected"]["thresholds_reached"])
                self.assertEqual([e["remaining_cents"] for e in entries], case["expected"]["remaining_cents"])

    def test_alerts_not_repeated(self):
        case = CASES["EC12_alerts_not_repeated"]
        got = [ref.new_alerts(s["reached"], s["previous"]) for s in case["input"]["steps"]]
        self.assertEqual(got, case["expected"]["new"])

    def test_savings(self):
        for case_id in ("EC13_savings_without_contributions", "EC14_savings_future_contribution"):
            with self.subTest(case_id):
                case, i = CASES[case_id], CASES[case_id]["input"]
                result = ref.savings_progress(i["goal"], i["contributions"], i["as_of"])
                for key, expected in case["expected"].items():
                    self.assertEqual(result[key], expected, key)

    def test_every_case_is_covered(self):
        covered = {"summarize", "balance", "simulate_import", "budget_entry", "new_alerts",
                   "savings_progress", "integration"}
        self.assertLessEqual({c["function"] for c in EDGE["cases"]}, covered)


if __name__ == "__main__":
    unittest.main()
