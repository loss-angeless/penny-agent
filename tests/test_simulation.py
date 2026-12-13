import json
from pathlib import Path
import tempfile
import unittest
import io
import sys
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
import yaml

from penny.storage.db import PennyDB
from penny.core.services import PennyService
from simulation.runtime.runner import evaluate_document, run
from simulation.runtime.output import _run_identity

class SilentDecision:
    async def choose(self, candidates, day, stale, last_sync):
        return {"status": "skipped"}


ROOT = Path(__file__).resolve().parents[1]

class SimulationTests(unittest.TestCase):
    def test_rome_timestamp_in_winter_and_summer(self):
        winter, metadata = _run_identity(datetime(2026, 12, 2, 19, 5, 24, tzinfo=timezone.utc))
        self.assertEqual(winter, "2026-12-02_20-05-24")
        self.assertEqual(metadata["started_at_rome"], "2026-12-02T20:05:24+01:00")
        self.assertEqual(metadata["started_at_utc"], "2026-12-02T19:05:24Z")
        summer, metadata = _run_identity(datetime(2026, 7, 2, 19, 5, 24, tzinfo=timezone.utc))
        self.assertEqual(summer, "2026-07-02_21-05-24")
        self.assertEqual(metadata["started_at_rome"], "2026-07-02T21:05:24+02:00")

    def test_terminal_streams_and_failure_are_captured(self):
        class NoisyService(PennyService):
            def handle_message(self, text):
                print("sample stdout")
                print("sample stderr", file=sys.stderr)
                return super().handle_message(text)
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            config = yaml.safe_load((ROOT / "config/simulation_profile_A.yml").read_text(encoding="utf-8"))
            config["paths"]["output"] = str(folder / "runs")
            config["simulation"]["duration_days"] = 1
            scenario = folder / "one_day.yml"
            scenario.write_text(yaml.safe_dump({"profile": "A", "profile_file": str(ROOT / "simulation/datasets/profiles/profile_A_config.json"), "history_file": str(ROOT / "simulation/datasets/profiles/profile_A.json"), "events": [{"day": 1, "type": "message", "text": "/balance", "expected_balance_cents": 1293497}]}), encoding="utf-8")
            config["simulation"]["scenario"] = str(scenario)
            config_path = folder / "config.yml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                result = run(config_path, service_factory=NoisyService, agent_factory=lambda *_: None, decider_factory=lambda *_: SilentDecision())
            log = (result / "run.log").read_text(encoding="utf-8")
            self.assertIn("sample stdout", out.getvalue())
            self.assertIn("sample stderr", err.getvalue())
            self.assertIn("sample stdout", log)
            self.assertIn("sample stderr", log)
            self.assertFalse((result / "snapshots").exists())
            self.assertTrue((result / "state.db").exists())
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                other = run(config_path, agent_factory=lambda *_: None, decider_factory=lambda *_: SilentDecision())
            self.assertNotEqual(result, other)
            def broken(db, account):
                print("initialization failed", file=sys.stderr)
                raise RuntimeError("sample failure")
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                with self.assertRaises(RuntimeError):
                    run(config_path, service_factory=broken, agent_factory=lambda *_: None, decider_factory=lambda *_: SilentDecision())
            logs = [(p / "run.log").read_text(encoding="utf-8") for p in (folder / "runs").iterdir()]
            self.assertTrue(any("initialization failed" in log and "sample failure" in log for log in logs))

    def test_review_failure_is_recorded_without_hiding_extraction_error(self):
        class UnavailableReview:
            def confirm_document(self, document_id, corrections):
                raise NotImplementedError("Review is not available")
        result = {}
        evaluate_document(UnavailableReview(), {"type": "document_proposal", "document_id": "doc",
            "fields": {"amount_cents": 9000}, "needs_confirmation": False},
            {"amount_cents": 9600}, True, result)
        evaluation = result["document_evaluation"]
        self.assertFalse(evaluation["extraction_passed"])
        self.assertIn("Review is not available", evaluation["review_error"])

    def test_isolation_history_and_duration(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            config = yaml.safe_load((ROOT / "config/simulation_profile_A.yml").read_text(encoding="utf-8"))
            config["paths"]["output"] = str(folder / "runs")
            config["paths"]["database"] = str(folder / "normal.db")
            # With one month of history the account's opening balance must include older movements.
            config["simulation"]["history_months"] = 1
            config_path = folder / "config.yml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            result = run(config_path, agent_factory=lambda *_: None, decider_factory=lambda *_: SilentDecision())
            self.assertFalse((folder / "normal.db").exists())
            events = json.loads((result / "events.json").read_text(encoding="utf-8"))
            self.assertTrue(next(event for event in events if event["type"] == "message")["passed"])
            self.assertTrue((result / "state.db").exists())
            self.assertFalse((result / "snapshots").exists())
            config["simulation"]["duration_days"] = 1
            scenario = folder / "outside.yml"
            scenario.write_text(yaml.safe_dump({
                "profile": "A", "profile_file": str(ROOT / "simulation/datasets/profiles/profile_A_config.json"),
                "history_file": str(ROOT / "simulation/datasets/profiles/profile_A.json"),
                "events": [{"day": 2, "type": "message", "text": "/balance"}],
            }), encoding="utf-8")
            config["simulation"]["scenario"] = str(scenario)
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "outside the simulation period"):
                run(config_path, agent_factory=lambda *_: None, decider_factory=lambda *_: SilentDecision())

    def test_timeline_documents_review_and_isolation(self):
        class FakePipeline:
            def __init__(self, db):
                self.db = db
                self.pending = {}
                self.seen = []

            def propose(self, path, profile_id):
                # The fake extractor only reads the uploaded file, never labels.
                extracted = json.loads(path.read_text(encoding="utf-8"))
                self.seen.append(extracted["document_id"])
                self.pending[extracted["document_id"]] = extracted
                return {"type": "document_proposal", "document_id": extracted["document_id"],
                        "fields": {"amount_cents": extracted["amount_cents"]},
                        "needs_confirmation": extracted["needs_confirmation"]}

            def confirm(self, document_id, corrections):
                proposal = self.pending[document_id]
                doc = {"document_id": document_id, "profile_id": "A", "document_type": "bill",
                       "service_type": "gas", "vendor": "Example", "amount_cents": proposal["amount_cents"],
                       "issue_date": None, "due_date": None, "category": "utilities", "file_path": document_id,
                       "file_sha256": (document_id[-1] * 64), "linked_transaction_id": None, "status": "confirmed"}
                doc.update(corrections)
                self.db.save_document(doc)
                return {"type": "document_confirmed"}

        class FakeService(PennyService):
            def __init__(self, db, account_id):
                super().__init__(db, account_id, FakePipeline(db))
            def handle_message(self, text):
                if text == "check":
                    return {"documents": self.db.connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
                            "date": self.current_date.isoformat()}
                return super().handle_message(text)

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            config = yaml.safe_load((ROOT / "config/simulation_profile_A.yml").read_text(encoding="utf-8"))
            config["paths"]["output"] = str(folder / "runs")
            config["paths"]["database"] = str(folder / "normal.db")
            config["simulation"]["duration_days"] = 9
            events = [{"day": 6, "type": "message", "text": "check"}]
            for number, (amount, needs_confirmation) in enumerate([(9600, False), (9000, True), (9000, False)], 1):
                document = folder / f"bill{number}.pdf"
                document.write_text(json.dumps({"document_id": f"DOC{number}", "amount_cents": amount,
                                                "needs_confirmation": needs_confirmation}), encoding="utf-8")
                labels = folder / f"bill{number}.json"
                labels.write_text(json.dumps({"amount_cents": 9600}), encoding="utf-8")
                events.append({"day": 7, "type": "upload_document", "file": str(document),
                               "expected": str(labels), "review": True})
            events.append({"day": 7, "type": "message", "text": "check"})
            scenario = folder / "scenario.yml"
            scenario.write_text(yaml.safe_dump({"profile": "A", "profile_file": str(ROOT / "simulation/datasets/profiles/profile_A_config.json"),
                "history_file": str(ROOT / "simulation/datasets/profiles/profile_A.json"), "events": events}), encoding="utf-8")
            config["simulation"]["scenario"] = str(scenario)
            config_file = folder / "config.yml"
            config_file.write_text(yaml.safe_dump(config), encoding="utf-8")
            result = run(config_file, service_factory=FakeService, agent_factory=lambda *_: None, decider_factory=lambda *_: SilentDecision())
            records = json.loads((result / "events.json").read_text(encoding="utf-8"))
            self.assertEqual(len([r for r in records if r["type"] == "day_tick"]), 9)
            messages = [r for r in records if r["type"] == "message"]
            self.assertEqual([r["response"]["documents"] for r in messages], [0, 3])
            self.assertEqual(messages[1]["response"]["date"], "2026-12-07")
            docs = [r["document_evaluation"] for r in records if r["type"] == "upload_document"]
            self.assertEqual([r["extraction_passed"] for r in docs], [True, False, False])
            self.assertEqual([r["confirmation_requested"] for r in docs], [False, True, False])
            self.assertTrue(all(r["final_matches_labels"] for r in docs))
            self.assertFalse((folder / "normal.db").exists())
            db = PennyDB(result / "state.db")
            try: self.assertEqual(db.get_balance("A")["balance_cents"], 1293497)
            finally: db.close()

    def test_missing_pipeline_is_reported_and_profile_b_is_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            profile = json.loads((ROOT / "simulation/datasets/profiles/profile_A_config.json").read_text(encoding="utf-8"))
            profile["profile"]["profile_id"] = "B"
            profile["account"]["account_id"] = "B"
            profile["account"]["profile_id"] = "B"
            for key in ("settings", "budgets", "savings_goals", "savings_contributions"):
                profile.pop(key, None)
            profile_path = folder / "profile.json"
            profile_path.write_text(json.dumps(profile), encoding="utf-8")
            history = folder / "history.json"
            history.write_text("[]", encoding="utf-8")
            doc = folder / "bill.pdf"
            doc.write_bytes(b"not an OCR fixture")
            labels = folder / "labels.json"
            labels.write_text('{"amount_cents": 9600}', encoding="utf-8")
            scenario = folder / "b.yml"
            scenario.write_text(yaml.safe_dump({"profile": "B", "profile_file": str(profile_path),
                "history_file": str(history), "events": [{"day": 1, "type": "upload_document",
                "file": str(doc), "expected": str(labels), "review": True}]}), encoding="utf-8")
            config = yaml.safe_load((ROOT / "config/simulation_profile_A.yml").read_text(encoding="utf-8"))
            config["paths"]["output"] = str(folder / "runs")
            config["simulation"].update({"profile": "B", "scenario": str(scenario), "duration_days": 1})
            config_file = folder / "config.yml"
            config_file.write_text(yaml.safe_dump(config), encoding="utf-8")
            result = run(config_file, service_factory=PennyService, agent_factory=lambda *_: None, decider_factory=lambda *_: SilentDecision())
            records = json.loads((result / "events.json").read_text(encoding="utf-8"))
            event = next(r for r in records if r["type"] == "upload_document")
            self.assertEqual(event["document_evaluation"]["status"], "unavailable")
            db = PennyDB(result / "state.db")
            try:
                self.assertEqual(db.get_balance("B")["balance_cents"], 320000)
                with self.assertRaises(ValueError):
                    db.get_balance("A")
            finally: db.close()

    def test_common_service_file_and_balance(self):
        db = PennyDB()
        self.addCleanup(db.close)
        db.initialize()
        data = json.loads((ROOT / "simulation/datasets/profiles/profile_A_config.json").read_text(encoding="utf-8"))
        with db.connection:
            db.connection.execute("INSERT INTO profiles VALUES (:profile_id,:name,:employment_type,:expected_monthly_income_cents)", data["profile"])
            db.connection.execute("INSERT INTO accounts VALUES (:account_id,:profile_id,:opening_balance_cents,:currency)", data["account"])
        service = PennyService(db, "A")
        transactions = json.loads((ROOT / 'simulation/datasets/profiles/profile_A.json').read_text(encoding='utf-8'))
        cash = next(row for row in transactions if row['kind'] == 'expense')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'cash.json'
            path.write_text(json.dumps([cash]), encoding='utf-8')
            self.assertEqual(service.handle_file(path)['imported'], 1)
            self.assertEqual(service.handle_file(path)['skipped_duplicates'], 1)
        self.assertEqual(service.handle_message("/balance")["balance_cents"], data['account']['opening_balance_cents'])
        self.assertEqual(service.handle_file("document.pdf")["type"], "unsupported_document")

if __name__ == "__main__": unittest.main()
