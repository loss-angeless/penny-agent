import asyncio
from datetime import date
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from penny.storage.db import PennyDB
from penny.documents.records.reminders import DocumentReminderProvider
from penny.documents.records.payment_status import record_bill_payment_status


ROOT = Path(__file__).resolve().parents[1]


class DocumentReminderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "penny.db"
        self.db = PennyDB(self.database)
        self.db.initialize()
        profile = json.loads(
            (ROOT / "simulation/datasets/profiles/profile_A_config.json").read_text(encoding="utf-8")
        )
        self.db.create_profile(profile, profile["account"])
        self.profile_id = profile["profile"]["profile_id"]
        self.account_id = profile["account"]["account_id"]

    def tearDown(self):
        self.db.close()

    def add_document(self, document_id, due_date, status="confirmed", payment_status="unknown"):
        self.db.save_document({
            "document_id": document_id,
            "profile_id": self.profile_id,
            "document_type": "bill",
            "service_type": "gas",
            "vendor": "Gas Demo",
            "amount_cents": 9600,
            "issue_date": "2026-11-10",
            "due_date": due_date,
            "category": "utilities",
            "file_path": f"{document_id}.pdf",
            "file_sha256": hashlib.sha256(document_id.encode()).hexdigest(),
            "linked_transaction_id": None,
            "status": status,
        })
        if payment_status != "unknown":
            result = record_bill_payment_status(
                self.db, self.profile_id, document_id, payment_status
            )
            self.assertNotIn("error", result)

    def context(self, current_date=date(2026, 12, 5)):
        return SimpleNamespace(
            account_id=self.account_id,
            current_date=current_date,
            database=self.database,
        )

    def test_collects_only_confirmed_deadlines_inclusive_window(self):
        self.add_document("past-due", "2026-12-04")
        self.add_document("due-today", "2026-12-05", payment_status="unknown")
        self.add_document("unpaid", "2026-12-07", payment_status="unpaid")
        self.add_document("paid", "2026-12-06", payment_status="paid")
        self.add_document("due-soon", "2026-12-12")
        self.add_document("too-late", "2026-12-13")
        self.add_document("no-due-date", None)
        self.add_document("pending", "2026-12-06", status="pending_review")
        self.add_document("rejected", "2026-12-07", status="rejected")

        events = asyncio.run(DocumentReminderProvider().collect(self.context()))

        self.assertEqual(
            [event["facts"]["document_id"] for event in events],
            ["due-today", "unpaid", "due-soon"],
        )
        self.assertEqual(events[0]["source"], "documents")
        self.assertEqual(events[0]["event_id"], "deadline:due-today:2026-12-05:stage-1")
        self.assertEqual(events[1]["facts"]["days_until_due"], 2)
        self.assertEqual(events[1]["facts"]["reminder_stage_days"], 3)
        self.assertEqual(events[0]["facts"]["payment_status"], "unknown")
        self.assertEqual(events[1]["facts"]["payment_status"], "unpaid")
        self.assertEqual(events[2]["facts"]["days_until_due"], 7)
        self.assertEqual(events[2]["facts"]["reminder_stage_days"], 7)

    def test_selects_first_due_milestone_and_catches_up_to_latest_missed_stage(self):
        self.add_document("seven-days", "2026-12-12")
        self.add_document("six-days", "2026-12-11")
        self.add_document("three-days", "2026-12-08")
        self.add_document("two-days", "2026-12-07")
        self.add_document("one-day", "2026-12-06")
        self.add_document("due-today", "2026-12-05")

        events = asyncio.run(DocumentReminderProvider().collect(self.context()))

        stages = {
            event["facts"]["document_id"]: event["facts"]["reminder_stage_days"]
            for event in events
        }
        self.assertEqual(stages, {
            "seven-days": 7,
            "six-days": 7,
            "three-days": 3,
            "two-days": 3,
            "one-day": 1,
            "due-today": 1,
        })

    def test_event_ids_are_stable_across_collections(self):
        self.add_document("same-doc", "2026-12-07")
        provider = DocumentReminderProvider(days=3)

        first = asyncio.run(provider.collect(self.context()))
        second = asyncio.run(provider.collect(self.context()))

        self.assertEqual(first, second)
        self.assertEqual(len({event["event_id"] for event in first}), len(first))

    def test_empty_history_does_not_create_missing_document_warnings(self):
        self.assertEqual(
            asyncio.run(DocumentReminderProvider().collect(self.context())),
            [],
        )

    def test_rejects_negative_reminder_window(self):
        with self.assertRaises(ValueError):
            DocumentReminderProvider(days=-1)


if __name__ == "__main__":
    unittest.main()
