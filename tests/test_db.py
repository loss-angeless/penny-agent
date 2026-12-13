import json
import sqlite3
import unittest
from pathlib import Path

from penny.storage.db import PennyDB

ROOT = Path(__file__).resolve().parents[1]


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = PennyDB()
        self.db.initialize()
        profile = json.loads((ROOT / "simulation/datasets/profiles/profile_A_config.json").read_text(encoding="utf-8"))
        self.rows = json.loads((ROOT / "simulation/datasets/profiles/profile_A.json").read_text(encoding="utf-8"))
        self.doc = {"document_id": "A_DOC_001", "profile_id": "A", "document_type": "bill",
                    "service_type": "gas", "vendor": "Gas Demo", "amount_cents": 9600,
                    "issue_date": "2026-11-10", "due_date": "2026-12-10", "category": "utilities",
                    "file_path": "bill.pdf", "file_sha256": "0" * 64,
                    "linked_transaction_id": "A_TX_0001", "status": "confirmed",
                    "payment_status": "unknown"}
        with self.db.connection:
            self.db.connection.execute("INSERT INTO profiles VALUES (:profile_id,:name,:employment_type,:expected_monthly_income_cents)", profile["profile"])
            self.db.connection.execute("INSERT INTO accounts VALUES (:account_id,:profile_id,:opening_balance_cents,:currency)", profile["account"])

    def tearDown(self):
        self.db.close()

    def test_create_profile_rolls_back_if_settings_are_invalid(self):
        profile_data = json.loads((ROOT / "simulation/datasets/profiles/profile_A_config.json").read_text(encoding="utf-8"))
        profile_data["budgets"][0]["limit_cents"] = -1
        db = PennyDB()
        self.addCleanup(db.close)
        db.initialize()

        with self.assertRaises(sqlite3.IntegrityError):
            db.create_profile(profile_data, profile_data["account"])

        self.assertEqual(db.connection.execute("SELECT COUNT(*) FROM profiles").fetchone()[0], 0)
        self.assertEqual(db.connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 0)

    def test_import_idempotence_and_boundaries(self):
        self.assertEqual(self.db.import_transactions("A", self.rows, "mock_bank")["imported"], 264)
        self.assertEqual(self.db.import_transactions("A", self.rows, "csv")["skipped_duplicates"], 264)
        self.assertEqual(self.db.get_balance("A")["balance_cents"], 1293497)
        self.assertEqual(len(self.db.get_transactions("A", "2026-11-28", "2026-11-29")), 3)
        self.assertEqual(len(self.db.get_transactions("A", "2026-11-01", "2026-12-01", "groceries")), 8)
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM import_batches").fetchone()[0], 2)

    def test_collision_is_not_silently_discarded(self):
        self.db.import_transactions("A", self.rows, "json")
        changed = dict(self.rows[0], amount_cents=-1)
        result = self.db.import_transactions("A", [changed], "json")
        self.assertEqual(result["imported"], 0)
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(self.db.get_balance("A")["balance_cents"], 1293497)

    def test_document_does_not_change_balance(self):
        self.db.import_transactions("A", self.rows, "mock_bank")
        before = self.db.get_balance("A")
        self.db.save_document(self.doc)
        self.assertEqual(self.db.get_document(self.doc["document_id"]), self.doc)
        self.assertEqual(self.db.get_balance("A"), before)

    def test_invalid_filters(self):
        for start, end, category in [("2026-11-01", "2026-11-01", None), ("2026-02-30", "2026-12-01", None), ("2026-11-01", "2026-12-01", "unknown")]:
            with self.assertRaises(ValueError):
                self.db.get_transactions("A", start, end, category)


if __name__ == "__main__":
    unittest.main()
