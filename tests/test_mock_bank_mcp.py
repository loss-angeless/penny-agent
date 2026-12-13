"""Integration checks against a real MCP server over local stdio."""
import asyncio
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest

from revoloot.bootstrap import create_bank
from penny.bank.client import call_bank, connect_bank
from penny.bank.ingestion import read_transactions
from revoloot.store import MockBankStore
from penny.bank.sync import sync_transactions
from penny.storage.db import PennyDB


ROOT = Path(__file__).resolve().parents[1]


class MockBankMCPTests(unittest.TestCase):
    def test_stdio_tools_future_visibility_and_sync(self):
        async def exercise(bank_path, bank, db, rows):
            async with connect_bank(bank_path) as session:
                names = {tool.name for tool in (await session.list_tools()).tools}
                self.assertTrue({"get_balance", "get_transactions", "get_account_info"} <= names)

                info = await call_bank(session, "get_account_info", {"account_id": "A"})
                self.assertEqual(info["account_id"], "A")
                balance = await call_bank(session, "get_balance", {"account_id": "A"})
                self.assertEqual(balance["balance_cents"], 1293497)

                params = {"account_id": "A", "start_date": "2025-12-01", "end_date": "2027-01-01"}
                visible = await call_bank(session, "get_transactions", params)
                self.assertEqual(len(visible["result"]), 264)
                groceries = await call_bank(session, "get_transactions", {**params, "category": "groceries"})
                self.assertEqual(len(groceries["result"]), 84)

                # The future row is already in the bank but hidden until its posted date.
                future = dict(rows[1], transaction_id="A_FUTURE", external_id="FUTURE_1", posted_at="2026-12-07")
                bank.add_transactions("A", [future])
                self.assertEqual(len((await call_bank(session, "get_transactions", params))["result"]), 264)
                self.assertEqual((await call_bank(session, "get_balance", {"account_id": "A"}))["balance_cents"], 1293497)

                first = await sync_transactions(session, db, "A", date(2026, 12, 1))
                self.assertEqual((first["imported"], first["skipped_duplicates"]), (0, 264))
                bank.set_date(date(2026, 12, 7))
                second = await sync_transactions(session, db, "A", date(2026, 12, 7))
                self.assertEqual((second["imported"], second["skipped_duplicates"]), (1, 264))
                self.assertEqual(db.get_balance("A")["balance_cents"], 1292057)
                self.assertEqual((await call_bank(session, "get_balance", {"account_id": "A"}))["balance_cents"], 1292057)
                repeated = await sync_transactions(session, db, "A", date(2026, 12, 7))
                self.assertEqual((repeated["imported"], repeated["skipped_duplicates"]), (0, 265))

                csv_rows, channel = read_transactions(ROOT / "simulation/datasets/profiles/profile_A.csv")
                self.assertEqual(db.import_transactions("A", csv_rows, channel)["skipped_duplicates"], 264)
                with self.assertRaises(RuntimeError):
                    await call_bank(session, "get_transactions", {**params, "category": "unknown"})

        with tempfile.TemporaryDirectory() as temp:
            bank_path = Path(temp) / "bank.db"
            profile_path = ROOT / "simulation/datasets/profiles/profile_A_config.json"
            history_path = ROOT / "simulation/datasets/profiles/profile_A.json"
            profile = json.loads(profile_path.read_text(encoding="utf-8"))
            rows, _ = read_transactions(history_path)
            create_bank(bank_path, profile_path, history_path, date(2026, 12, 1))
            with self.assertRaises(FileExistsError):
                create_bank(bank_path, profile_path, history_path, date(2026, 12, 1))

            bank = MockBankStore(bank_path)
            db = PennyDB(Path(temp) / "penny.db")
            try:
                db.initialize()
                db.create_profile(profile, profile["account"])
                db.import_transactions("A", rows, "mock_bank")
                asyncio.run(exercise(bank_path, bank, db, rows))
            finally:
                bank.close()
                db.close()


if __name__ == "__main__":
    unittest.main()
