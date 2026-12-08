"""Checks on the A/B dataset: reproducibility, contract, format consistency and scenario properties."""
import csv
import hashlib
import json
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

from penny.storage.contracts import validate_budget, validate_transaction
from simulation import build_scenarios, generate_documents, generate_profiles as gen, reference_outputs as ref
from simulation.runner import run

class SilentDecision:
    async def choose(self, candidates, day, stale, last_sync):
        return {"status": "skipped"}


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "simulation/datasets"
PROFILES = ("A", "B")
CATEGORY = {"A": "groceries", "B": "transport"}  # category of each profile's demo events


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class SendFirst:
    """Test decider: always sends the first eligible candidate."""

    async def choose(self, candidates, day, stale=False, last_sync=None):
        return {"status": "ready", "event_id": candidates[0]["event_id"], "message": "Synthetic check-in"}


class DatasetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset = gen.generate_profiles(gen.DEFAULT_SEED)
        cls.expected = ref.expected_results(DATA)

    def test_same_seed_same_data_different_seed_different_data(self):
        self.assertEqual(gen.generate_profiles(gen.DEFAULT_SEED), self.dataset)
        self.assertNotEqual(gen.generate_profiles(gen.DEFAULT_SEED + 1)["A"]["transactions"],
                            self.dataset["A"]["transactions"])

    def test_committed_files_match_generator(self):
        """Files in simulation/datasets come from the default seed and were not edited by hand."""
        for pid in PROFILES:
            with self.subTest(pid):
                self.assertEqual(read_json(DATA / f"profile_{pid}.json"), self.dataset[pid]["transactions"])
                self.assertEqual(read_json(DATA / f"profile_{pid}_config.json"), self.dataset[pid]["config"])
                self.assertEqual(read_json(DATA / f"demo_events_{pid}.json"), self.dataset[pid]["demo_events"])

    def test_manifest_hashes(self):
        manifest = read_json(DATA / "profiles_manifest.json")
        self.assertEqual(manifest["seed"], gen.DEFAULT_SEED)
        for name, digest in manifest["files_sha256"].items():
            self.assertEqual(hashlib.sha256((DATA / name).read_bytes()).hexdigest(), digest, name)

    def test_csv_equals_json(self):
        for pid in PROFILES:
            for stem in (f"profile_{pid}", f"demo_events_{pid}"):
                with self.subTest(stem):
                    with (DATA / f"{stem}.csv").open(encoding="utf-8", newline="") as handle:
                        self.assertEqual(next(csv.reader(handle)), gen.CSV_FIELDS)
                    self.assertEqual(ref.load_transactions_csv(DATA / f"{stem}.csv"), read_json(DATA / f"{stem}.json"))

    def test_contract_validation(self):
        for pid in PROFILES:
            for row in self.dataset[pid]["transactions"] + self.dataset[pid]["demo_events"]:
                validate_transaction(row)
            for budget in self.dataset[pid]["config"]["budgets"]:
                validate_budget(budget)

    def test_ids_period_and_demo_separation(self):
        for pid in PROFILES:
            with self.subTest(pid):
                history, demo = self.dataset[pid]["transactions"], self.dataset[pid]["demo_events"]
                ids = [t["transaction_id"] for t in history + demo]
                external = [t["external_id"] for t in history + demo]
                self.assertEqual(len(set(ids)), len(ids))
                self.assertEqual(len(set(external)), len(external))
                self.assertEqual([t["transaction_id"] for t in history],
                                 [f"{pid}_TX_{i:04d}" for i in range(1, len(history) + 1)])
                self.assertTrue(all(t["account_id"] == pid and t["source"] == "mock_bank" for t in history + demo))
                self.assertTrue(all(ref.in_period(t, ref.HISTORY_START, ref.HISTORY_END) for t in history))
                self.assertTrue(all(t["posted_at"][:7] == ref.DEMO_MONTH for t in demo))
                self.assertEqual([t["posted_at"] for t in history], sorted(t["posted_at"] for t in history))

    def test_twelve_months_and_budgets(self):
        for pid in PROFILES:
            months = {t["posted_at"][:7] for t in self.dataset[pid]["transactions"]}
            self.assertEqual(len(months), 12)
            self.assertEqual(months | {ref.DEMO_MONTH}, {b["month"] for b in self.dataset[pid]["config"]["budgets"]})

    def test_document_candidates_match_ledger(self):
        for pid in PROFILES:
            by_id = {t["transaction_id"]: t for t in self.dataset[pid]["transactions"]}
            for doc in self.dataset[pid]["documents"]:
                tx = by_id[doc["transaction_id"]]
                self.assertEqual(doc["amount_cents"], -tx["amount_cents"])
                self.assertEqual((tx["category"], doc["due_date"]), ("utilities", tx["posted_at"]))
                self.assertLess(doc["issue_date"], doc["due_date"])

    def test_legitimate_duplicates_present(self):
        coffees = [t for t in self.dataset["A"]["transactions"]
                   if t["posted_at"] == "2026-10-10" and t["description"] == "Coffee"]
        self.assertEqual(len(coffees), 2)
        self.assertNotEqual(coffees[0]["external_id"], coffees[1]["external_id"])

    def test_expected_files_up_to_date(self):
        self.assertEqual(read_json(DATA / "expected_results.json"), json.loads(json.dumps(self.expected)))
        questions = read_json(ROOT / "simulation/llm_questions.json")
        resolved = ref.resolve_questions(self.expected, questions)
        self.assertEqual(len({q["id"] for q in questions}), len(questions))
        self.assertEqual(read_json(DATA / "llm_questions_expected.json"), json.loads(json.dumps(resolved)))

    def test_scenario_properties(self):
        a, b = self.expected["profiles"]["A"], self.expected["profiles"]["B"]
        # A: predictable budget, no critical month, never overdrawn
        self.assertEqual(a["derived"]["months_with_critical_budget"], [])
        self.assertGreater(a["min_daily_balance"]["balance_cents"], 0)
        # B: at least one critical month and months with more out than in, but never overdrawn
        self.assertTrue(b["derived"]["months_with_critical_budget"])
        self.assertTrue(b["derived"]["months_with_negative_net"])
        self.assertGreaterEqual(b["min_daily_balance"]["balance_cents"], 0)
        spread = lambda p: (max(m["income_cents"] for m in p["months"].values())
                            - min(m["income_cents"] for m in p["months"].values()))
        self.assertLess(spread(a), spread(b))

    def test_demo_warning_then_critical_once(self):
        for pid in PROFILES:
            steps = self.expected["profiles"][pid]["demo"]["steps"]
            self.assertEqual([s["budget"]["level"] for s in steps], ["ok", "warning", "critical"])
            self.assertEqual([len(s["new_alerts"]) for s in steps], [0, 1, 1])
            self.assertTrue(all(s["new_alerts_on_repeated_polling"] == [] for s in steps))

    def test_totals_add_up(self):
        for p in self.expected["profiles"].values():
            self.assertEqual(sum(m["spent_cents"] for m in p["months"].values()), p["totals"]["spent_cents"])
            self.assertEqual(sum(m["income_cents"] for m in p["months"].values()), p["totals"]["income_cents"])
            self.assertEqual(sum(w["spent_cents"] for w in p["weeks"].values()), p["totals"]["spent_cents"])
            self.assertEqual(p["opening_balance_cents"] + p["totals"]["net_cents"], p["closing_balance_cents"])


class DocumentsTest(unittest.TestCase):
    """Synthetic documents: reproducible, and every label matches a posted transaction."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.manifest = generate_documents.generate(Path(cls.temp.name), manifest_path=None)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_manifest_up_to_date(self):
        self.assertEqual(read_json(DATA / "documents_manifest.json"), self.manifest)

    def test_pdfs_are_reproducible(self):
        for doc in self.manifest["documents"]:
            if doc["format"] == "pdf":
                with self.subTest(doc["file"]):
                    path = Path(self.temp.name) / doc["profile_id"] / Path(doc["file"]).name
                    self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), doc["pdf_sha256"])
                    self.assertEqual(read_json(path.with_suffix(".labels.json")), doc["labels"])

    def test_labels_match_ledger(self):
        ledgers = {pid: {t["transaction_id"]: t for t in read_json(DATA / f"profile_{pid}.json")} for pid in PROFILES}
        for doc in self.manifest["documents"]:
            with self.subTest(doc["file"]):
                tx = ledgers[doc["profile_id"]][doc["linked_transaction_id"]]
                labels = doc["labels"]
                self.assertEqual(labels["amount_cents"], -tx["amount_cents"])
                self.assertEqual(labels["category"], tx["category"])
                self.assertLessEqual(labels["issue_date"], tx["posted_at"])
                if labels["due_date"] is not None:
                    self.assertEqual(labels["due_date"], tx["posted_at"])
                self.assertEqual(set(labels), {"document_type", "service_type", "vendor", "amount_cents",
                                               "issue_date", "due_date", "category"})

    def test_latest_bills_cover_the_document_questions(self):
        expected = read_json(DATA / "expected_results.json")
        for pid, service in (("A", "gas"), ("B", "electricity")):
            latest = expected["profiles"][pid]["documents"]["latest_bill_by_service"][service]
            self.assertIn(latest["transaction_id"],
                          [d["linked_transaction_id"] for d in self.manifest["documents"] if d["format"] == "pdf"])


class ScenarioRunTest(unittest.TestCase):
    def test_scenarios_up_to_date(self):
        questions = read_json(ROOT / "simulation/llm_questions.json")
        expected = read_json(DATA / "expected_results.json")
        for pid in PROFILES:
            stored = yaml.safe_load((ROOT / f"simulation/scenarios/profile_{pid}.yml").read_text(encoding="utf-8"))
            self.assertEqual(stored, build_scenarios.scenario_for(pid, expected, questions))

    def test_runner_balances_match_ground_truth(self):
        """Run both scenarios separately in the shared runner: every balance check must pass.
        A fake decider always sends the first eligible candidate, so the check-in rules
        (weekly limit, repeated event, days without candidates) give known results."""
        generate_documents.generate(manifest_path=None)  # the scenarios upload these files
        with tempfile.TemporaryDirectory() as temp:
            for pid in PROFILES:
                with self.subTest(pid):
                    config = build_scenarios.config_for(pid)
                    config["paths"]["output"] = str(Path(temp) / f"runs_{pid}")
                    config_file = Path(temp) / f"config_{pid}.yml"
                    config_file.write_text(yaml.safe_dump(config), encoding="utf-8")
                    # The scanned fixture exercises the pipeline with deterministic OCR text;
                    # this test does not run or download Tesseract.
                    scan_text = ('Gas Demo\nBOLLETTA GAS\nFornitore: Gas Demo\n'
                                 'Data emissione: 31/07/2026\nTotale da pagare: 39,16 EUR\n'
                                 'Scadenza: 20/08/2026')
                    with patch('penny.documents.ingestion.pipeline.extract_text_from_image', return_value=scan_text):
                        run_dir = run(config_file, agent_factory=lambda *_: None, decider_factory=lambda *_: SendFirst())
                    records = read_json(run_dir / "events.json")
                    wakes = [r for r in records if r['type'] == 'proactive_wake']
                    self.assertEqual(len(wakes), 42)
                    selected = [ident for wake in wakes for ident in wake['response']['selected_ids']]
                    self.assertEqual(len(selected), len(set(selected)))
                    self.assertIn(f"finance:{pid}:2026-12:{CATEGORY[pid]}:80", selected)
                    self.assertIn(f"finance:{pid}:2026-12:{CATEGORY[pid]}:100", selected)
                    uploads = [r for r in records if r["type"] == "upload_document"]
                    self.assertEqual(len(uploads), 4 if pid == "A" else 3)
                    self.assertTrue(all(r["day"] == 3 for r in uploads))
                    self.assertTrue(all(r.get('document_evaluation', {}).get('extraction_passed') for r in uploads), uploads)
                    self.assertTrue(all(r.get('document_evaluation', {}).get('final_matches_labels') for r in uploads), uploads)
                    checks = [r for r in records if "expected_balance_cents" in r]
                    self.assertEqual(len(checks), 7)
                    self.assertTrue(all(r.get("passed") for r in checks), checks)
                    self.assertFalse([r for r in records if "error" in r])
                    self.assertEqual(len([r for r in records if r["type"] == "bank_sync"]), 14)
                    events = [r for r in records if r["type"] == "bank_transaction"]
                    # The bank cutoff is yesterday. Today's movements become visible tomorrow.
                    daily = {r['day']: r['response'] for r in records if r['type'] == 'bank_sync'}
                    self.assertTrue(all(r["sync"]["imported"] == 0 for r in events))
                    for event in events:
                        self.assertEqual(daily[event['day'] + 1]['imported'], 1)

                    for db_name in ("bank.db", "state.db"):
                        connection = sqlite3.connect(run_dir / db_name)
                        try:
                            count = connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
                        finally:
                            connection.close()
                        expected = read_json(DATA / "expected_results.json")
                        # The four bank events include a withdrawal. Only Penny imports the cash file.
                        self.assertEqual(len(events), 4)
                        self.assertEqual(count, expected["profiles"][pid]["transaction_count"] + 4
                                         + int(db_name == "state.db"))


if __name__ == "__main__":
    unittest.main()
