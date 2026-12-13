"""Test-matrix rows T02, T03, T05 and T06 (simulation/test_plan.md) on Penny's ledger, for both profiles."""
import json
from pathlib import Path
import unittest

from penny.storage.db import PennyDB
from simulation.evaluation.reference_outputs import load_transactions_csv

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "simulation/datasets/profiles"
TRUTH = json.loads((DATA.parent / "references" / "expected_results.json").read_text(encoding="utf-8"))["profiles"]


class MatrixChecks(unittest.TestCase):
    def ledger(self, pid):
        db = PennyDB()
        db.initialize()
        self.addCleanup(db.close)
        config = json.loads((DATA / f"profile_{pid}_config.json").read_text(encoding="utf-8"))
        with db.connection:
            db.connection.execute("INSERT INTO profiles VALUES (:profile_id,:name,:employment_type,"
                                  ":expected_monthly_income_cents)", config["profile"])
            db.connection.execute("INSERT INTO accounts VALUES (:account_id,:profile_id,:opening_balance_cents,"
                                  ":currency)", config["account"])
        return db, config

    def test_t02_csv_then_json_no_double_counting(self):
        for pid in "AB":
            with self.subTest(pid):
                db, _ = self.ledger(pid)
                rows = json.loads((DATA / f"profile_{pid}.json").read_text(encoding="utf-8"))
                first = db.import_transactions(pid, load_transactions_csv(DATA / f"profile_{pid}.csv"), "csv")
                second = db.import_transactions(pid, rows, "json")
                self.assertEqual(first["imported"], len(rows))
                self.assertEqual((second["imported"], second["skipped_duplicates"], second["errors"]), (0, len(rows), []))
                self.assertEqual(db.get_balance(pid)["balance_cents"], TRUTH[pid]["closing_balance_cents"])

    def test_t03_unknown_category_is_rejected(self):
        db, _ = self.ledger("A")
        row = json.loads((DATA / "profile_A.json").read_text(encoding="utf-8"))[0]
        result = db.import_transactions("A", [dict(row, category="crypto")], "json")
        self.assertEqual(result["imported"], 0)
        self.assertEqual(len(result["errors"]), 1)

    def test_t05_november_transactions_match_ground_truth(self):
        for pid in "AB":
            with self.subTest(pid):
                db, _ = self.ledger(pid)
                db.import_transactions(pid, json.loads((DATA / f"profile_{pid}.json").read_text(encoding="utf-8")), "json")
                month = TRUTH[pid]["months"]["2026-11"]
                rows = db.get_transactions(pid, "2026-11-01", "2026-12-01")
                self.assertEqual(len(rows), month["transaction_count"])
                self.assertEqual(-sum(r["amount_cents"] for r in rows if r["kind"] in ("expense", "refund")),
                                 month["spent_cents"])
                groceries = db.get_transactions(pid, "2026-11-01", "2026-12-01", "groceries")
                self.assertEqual(-sum(r["amount_cents"] for r in groceries), month["spent_by_category"]["groceries"])

    def test_t06_account_info_matches_config(self):
        for pid in "AB":
            with self.subTest(pid):
                db, config = self.ledger(pid)
                self.assertEqual(db.get_account_info(pid), config["account"])


if __name__ == "__main__":
    unittest.main()
