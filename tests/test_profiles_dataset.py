"""Checks on the A/B dataset and the 90-day scenarios: reproducibility, contract, formats,
scenario properties, bill PDFs and a full deterministic run of both profiles."""
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

from penny.storage.contracts import validate_budget, validate_transaction
from simulation.generation import build_scenarios, generate_documents, generate_profiles as gen
from simulation.evaluation import check_run, reference_outputs as ref
from simulation.runtime.decisions import ScriptedDecision
from simulation.runtime.runner import pdf_route, run

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "simulation/datasets"
PROFILES = ("A", "B")
SIM_START, SIM_END = "2026-12-01", "2027-03-01"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class DatasetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset = gen.generate_profiles(gen.DEFAULT_SEED)
        cls.expected = ref.expected_results(DATA)

    def test_same_seed_same_data_different_seed_different_data(self):
        self.assertEqual(gen.generate_profiles(gen.DEFAULT_SEED), self.dataset)
        other = gen.generate_profiles(gen.DEFAULT_SEED + 1)
        self.assertNotEqual(other["A"]["transactions"], self.dataset["A"]["transactions"])
        self.assertNotEqual(other["A"]["timeline"], self.dataset["A"]["timeline"])

    def test_committed_files_match_generator(self):
        """Files in simulation/datasets come from the default seed and were not edited by hand."""
        for pid in PROFILES:
            with self.subTest(pid):
                self.assertEqual(read_json(DATA / "profiles" / f"profile_{pid}.json"), self.dataset[pid]["transactions"])
                self.assertEqual(read_json(DATA / "profiles" / f"profile_{pid}_config.json"), self.dataset[pid]["config"])
                self.assertEqual(read_json(DATA / "profiles" / f"timeline_{pid}.json"), self.dataset[pid]["timeline"])
        self.assertEqual(read_json(DATA / "cash" / "cash_uploads.json"), gen.cash_uploads())

    def test_manifest_hashes(self):
        manifest = read_json(DATA / "profiles" / "profiles_manifest.json")
        self.assertEqual(manifest["seed"], gen.DEFAULT_SEED)
        self.assertEqual(manifest["simulation_period"], {"start": SIM_START, "end_exclusive": SIM_END, "days": 90})
        for name, digest in manifest["files_sha256"].items():
            self.assertEqual(hashlib.sha256((DATA / name).read_bytes()).hexdigest(), digest, name)

    def test_csv_equals_json(self):
        for pid in PROFILES:
            for stem in (f"profile_{pid}", f"timeline_{pid}"):
                with self.subTest(stem):
                    with (DATA / "profiles" / f"{stem}.csv").open(encoding="utf-8", newline="") as handle:
                        self.assertEqual(next(csv.reader(handle)), gen.CSV_FIELDS)
                    self.assertEqual(ref.load_transactions_csv(DATA / "profiles" / f"{stem}.csv"), read_json(DATA / "profiles" / f"{stem}.json"))

    def test_contract_validation(self):
        gen.validate_dataset(self.dataset)
        for pid in PROFILES:
            for row in self.dataset[pid]["transactions"] + self.dataset[pid]["timeline"]:
                validate_transaction(row)
            for budget in self.dataset[pid]["config"]["budgets"]:
                validate_budget(budget)

    def test_ids_periods_and_separation(self):
        for pid in PROFILES:
            with self.subTest(pid):
                history, timeline = self.dataset[pid]["transactions"], self.dataset[pid]["timeline"]
                ids = [t["transaction_id"] for t in history + timeline]
                external = [t["external_id"] for t in history + timeline]
                self.assertEqual(len(set(ids)), len(ids))
                self.assertEqual(len(set(external)), len(external))
                self.assertEqual([t["transaction_id"] for t in history],
                                 [f"{pid}_TX_{i:04d}" for i in range(1, len(history) + 1)])
                self.assertEqual([t["transaction_id"] for t in timeline],
                                 [f"{pid}_TX_{i:04d}" for i in range(9001, 9001 + len(timeline))])
                self.assertTrue(all(t["account_id"] == pid and t["source"] == "mock_bank" for t in history + timeline))
                self.assertTrue(all(ref.in_period(t, ref.HISTORY_START, ref.HISTORY_END) for t in history))
                # No future simulation transaction is part of the initial history.
                self.assertTrue(all(ref.in_period(t, SIM_START, SIM_END) for t in timeline))
                for rows in (history, timeline):
                    self.assertEqual([t["posted_at"] for t in rows], sorted(t["posted_at"] for t in rows))

    def test_timeline_covers_day_1_to_day_90(self):
        for pid in PROFILES:
            with self.subTest(pid):
                months = {t["posted_at"][:7] for t in self.dataset[pid]["timeline"]}
                self.assertEqual(months, {"2026-12", "2027-01", "2027-02"})
                dates = [t["posted_at"] for t in self.dataset[pid]["timeline"]]
                self.assertLessEqual(min(dates), "2026-12-03")
                self.assertGreaterEqual(max(dates), "2027-02-25")
                self.assertLessEqual(max(dates), "2027-02-28")
                kinds = {t["kind"] for t in self.dataset[pid]["timeline"]}
                self.assertEqual(kinds, {"income", "expense", "refund", "withdrawal"})
                withdrawals = [t for t in self.dataset[pid]["timeline"] if t["kind"] == "withdrawal"]
                self.assertTrue(all(t["category"] is None for t in withdrawals))

    def test_twelve_months_and_budgets(self):
        for pid in PROFILES:
            months = {t["posted_at"][:7] for t in self.dataset[pid]["transactions"]}
            self.assertEqual(len(months), 12)
            budget_months = {b["month"] for b in self.dataset[pid]["config"]["budgets"]}
            self.assertEqual(budget_months, months | {"2026-12", "2027-01", "2027-02"})
            gen.timeline_budgets_are_constant(self.dataset[pid]["config"])

    def test_document_candidates_match_ledger(self):
        for pid in PROFILES:
            ledger = self.dataset[pid]["transactions"] + self.dataset[pid]["timeline"]
            by_id = {t["transaction_id"]: t for t in ledger}
            for doc in self.dataset[pid]["documents"]:
                tx = by_id[doc["transaction_id"]]
                self.assertEqual(doc["amount_cents"], -tx["amount_cents"])
                self.assertEqual((tx["category"], doc["due_date"]), ("utilities", tx["posted_at"]))
                self.assertLess(doc["issue_date"], doc["due_date"])

    def test_legitimate_duplicates_present(self):
        for rows, day in ((self.dataset["A"]["transactions"], "2026-10-10"), (self.dataset["A"]["timeline"], "2027-01-10")):
            coffees = [t for t in rows if t["posted_at"] == day and t["description"] == "Coffee"]
            self.assertEqual(len(coffees), 2)
            self.assertNotEqual(coffees[0]["external_id"], coffees[1]["external_id"])

    def test_expected_files_up_to_date(self):
        self.assertEqual(read_json(DATA / "references" / "expected_results.json"), json.loads(json.dumps(self.expected)))
        questions = read_json(ROOT / "simulation/evaluation/llm_questions.json")
        resolved = ref.resolve_questions(self.expected, questions)
        self.assertEqual(len({q["id"] for q in questions}), len(questions))
        self.assertEqual(read_json(DATA / "references" / "llm_questions_expected.json"), json.loads(json.dumps(resolved)))
        self.assertTrue(all(1 <= q["day"] <= 90 for q in questions))

    def test_history_properties(self):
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

    def test_timeline_budget_situations(self):
        """Both profiles go through ok, warning and critical budgets at known times, differently."""
        for pid in PROFILES:
            levels = {e["level"] for m in self.expected["profiles"][pid]["timeline"]["months"].values()
                      for e in m["budget_status"].values()}
            self.assertEqual(levels, {"ok", "warning", "critical"}, pid)
        a = self.expected["profiles"]["A"]["timeline"]
        b = self.expected["profiles"]["B"]["timeline"]
        self.assertNotEqual([e["event_key"][2:] for e in a["threshold_events"]],
                            [e["event_key"][2:] for e in b["threshold_events"]])
        # B's lean January: more money goes out than comes in.
        january = b["months"]["2027-01"]
        self.assertLess(january["income_cents"], january["spent_cents"] + january["withdrawals_cents"])

    def test_withdrawal_and_cash_are_separate(self):
        """Overview example: a EUR 200 withdrawal then a EUR 30 cash grocery expense."""
        timeline = self.expected["profiles"]["A"]["timeline"]
        balances = timeline["daily_balance_cents"]
        # Posted on 2026-12-14 (day 14), visible on day 15 together with that day's other bank movements.
        day_14 = [t for t in self.dataset["A"]["timeline"] if t["posted_at"] == "2026-12-14"]
        withdrawals = [t for t in day_14 if t["kind"] == "withdrawal"]
        self.assertEqual([t["amount_cents"] for t in withdrawals], [-20000])
        self.assertIsNone(withdrawals[0]["category"])
        self.assertEqual(balances["15"] - balances["14"], sum(t["amount_cents"] for t in day_14))
        # The cash file uploaded on day 16 does not change the bank balance...
        self.assertEqual(timeline["checkpoints"]["16"]["balance_cents"], balances["16"])
        self.assertEqual(timeline["checkpoints"]["16"]["cash_spent_month_cents"], 3000)
        # ...but counts as grocery spending, while the withdrawal is not spending.
        december = timeline["months"]["2026-12"]
        self.assertEqual(december["withdrawals_cents"], 20000)
        self.assertNotIn(None, december["spent_by_category"])
        self.assertEqual(december["cash_spent_cents"], 3000 + 1800)

    def test_cash_upload_cases(self):
        outcomes = {(pid, o["day"]): o for pid in PROFILES
                    for o in self.expected["profiles"][pid]["timeline"]["cash_uploads"]}
        self.assertEqual(outcomes[("A", 34)]["skipped_duplicates"], 2)          # repeated upload
        self.assertEqual(outcomes[("A", 58)]["error_rows"], [1])                # ID conflict
        self.assertEqual(outcomes[("B", 40)]["error_rows"], [2, 3])             # invalid rows
        self.assertEqual(outcomes[("B", 40)]["imported"], 2)
        self.assertEqual(outcomes[("B", 47)]["status"], "rejected")             # not an expense
        self.assertEqual(outcomes[("B", 11)]["skipped_duplicates"], 2)

    def test_cash_files_need_no_payment_method(self):
        for name in gen.CASH_FILES:
            path = DATA / "cash" / name
            rows = ref.load_rows(path)
            self.assertTrue(rows)
            self.assertFalse({"payment_method", "method"} & set(rows[0]), name)


class DocumentsTest(unittest.TestCase):
    """Bill PDFs only: half with a text layer, half scanned, labels from the ledger."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.manifest = generate_documents.generate(Path(cls.temp.name), manifest_path=None)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def path(self, doc):
        return Path(self.temp.name) / doc["profile_id"] / Path(doc["file"]).name

    def test_manifest_up_to_date(self):
        self.assertEqual(read_json(DATA / "documents" / "documents_manifest.json"), self.manifest)

    def test_bills_only_and_balanced_routes(self):
        documents = self.manifest["documents"]
        self.assertTrue(all(d["labels"]["document_type"] == "bill" for d in documents))
        self.assertTrue(all(d["file"].endswith(".pdf") for d in documents))
        for pid in PROFILES:
            routes = [d["route"] for d in documents if d["profile_id"] == pid and d["route"] != "invalid"]
            self.assertGreaterEqual(len(routes), 5)
            self.assertLessEqual(abs(routes.count("text") - routes.count("ocr")), 1, pid)
        self.assertEqual([d["case"] for d in documents if d["route"] == "invalid"], ["corrupt"])

    def test_text_pdfs_are_reproducible(self):
        for doc in self.manifest["documents"]:
            if doc["route"] != "ocr":
                with self.subTest(doc["file"]):
                    self.assertEqual(hashlib.sha256(self.path(doc).read_bytes()).hexdigest(), doc["sha256"])
                    self.assertEqual(read_json(self.path(doc).with_suffix(".labels.json")), doc["labels"])

    def test_routes_are_real(self):
        """A plain PDF text extractor reads the text bills and finds nothing in the scans."""
        for doc in self.manifest["documents"]:
            with self.subTest(doc["file"]):
                data = self.path(doc).read_bytes()
                self.assertTrue(data.startswith(b"%PDF"))
                self.assertEqual(pdf_route(self.path(doc)), doc["route"])
                if doc["route"] == "text":
                    self.assertIn("Totale da pagare", generate_documents.pdf_text(data))

    def test_labels_match_ledger(self):
        ledgers = {pid: {t["transaction_id"]: t for t in read_json(DATA / "profiles" / f"profile_{pid}.json")
                         + read_json(DATA / "profiles" / f"timeline_{pid}.json")} for pid in PROFILES}
        for doc in self.manifest["documents"]:
            with self.subTest(doc["file"]):
                tx = ledgers[doc["profile_id"]][doc["linked_transaction_id"]]
                labels = doc["labels"]
                self.assertEqual(labels["amount_cents"], -tx["amount_cents"])
                self.assertEqual(labels["category"], tx["category"])
                self.assertLessEqual(labels["issue_date"], tx["posted_at"])
                if doc["case"] == "missing_due_date":
                    self.assertIsNone(labels["due_date"])
                else:
                    self.assertEqual(labels["due_date"], tx["posted_at"])
                self.assertEqual(set(labels), {"document_type", "service_type", "vendor", "amount_cents",
                                               "issue_date", "due_date", "category"})

    def test_upload_days_spread_over_the_run(self):
        for pid in PROFILES:
            days = [d["upload_day"] for d in self.manifest["documents"] if d["profile_id"] == pid]
            self.assertLessEqual(min(days), 3)
            self.assertGreaterEqual(max(days), 60)
            for doc in self.manifest["documents"]:
                if doc["profile_id"] == pid and doc["labels"]["due_date"] and doc["labels"]["due_date"] >= SIM_START:
                    due_day = (generate_documents.date.fromisoformat(doc["labels"]["due_date"])
                               - generate_documents.SIM_START).days + 1
                    self.assertLess(doc["upload_day"], due_day, doc["file"])

    def test_latest_bills_cover_the_document_questions(self):
        expected = read_json(DATA / "references" / "expected_results.json")
        for pid, service in (("A", "gas"), ("B", "electricity")):
            latest = expected["profiles"][pid]["documents"]["latest_bill_by_service"][service]
            self.assertIn(latest["transaction_id"],
                          [d["linked_transaction_id"] for d in self.manifest["documents"] if d["upload_day"] <= 3])


def ocr_from_lines():
    """Deterministic stand-in for Tesseract: returns the text each scanned bill was drawn from."""
    candidates = read_json(DATA / "documents" / "document_candidates.json")
    lines = {f"{d['name']}.pdf": "\n".join(d["lines"]) for d in generate_documents.select_documents(candidates)}
    # The runner copies each input as `<nnn>_<name>`, so match on the original name.
    return lambda path: [lines[Path(path).name.split("_", 1)[1] if Path(path).name not in lines else Path(path).name]]


class ScenarioRunTest(unittest.TestCase):
    def test_scenarios_up_to_date(self):
        questions = read_json(ROOT / "simulation/evaluation/llm_questions.json")
        expected = read_json(DATA / "references" / "expected_results.json")
        for pid in PROFILES:
            stored = yaml.safe_load((ROOT / f"simulation/scenarios/profile_{pid}.yml").read_text(encoding="utf-8"))
            self.assertEqual(stored, build_scenarios.scenario_for(pid, expected, questions))
            config = yaml.safe_load((ROOT / f"config/simulation_profile_{pid}.yml").read_text(encoding="utf-8"))
            self.assertEqual(config, build_scenarios.config_for(pid))
            self.assertEqual(config["simulation"]["duration_days"], 90)

    def test_scenarios_differ_and_cover_days_1_to_90(self):
        scenarios = {pid: build_scenarios.scenario_for(pid, read_json(DATA / "references" / "expected_results.json"),
                                                       read_json(ROOT / "simulation/evaluation/llm_questions.json"))
                     for pid in PROFILES}
        for pid, scenario in scenarios.items():
            days = {event["day"] for event in scenario["events"]}
            self.assertIn(1, days)
            self.assertIn(90, days)
            quiet = set(range(1, 91)) - {e["day"] for e in scenario["events"] if e["type"] == "message"}
            self.assertGreater(len(quiet), 45, pid)   # many days without user messages
        # Savings menu messages are shared UI steps; compare the independent conversations.
        texts = {pid: [e.get("text") for e in s["events"] if e["type"] == "message" and e.get('flow') not in ('savings', 'commitment_confirmation')] for pid, s in scenarios.items()}
        self.assertLess(len(set(texts["A"]) & set(texts["B"])), 5)

    def test_events_outside_the_period_are_rejected(self):
        from simulation.runtime.scenario import _group_events
        from datetime import date
        with self.assertRaises(ValueError):
            _group_events([{"day": 91, "type": "message", "text": "x"}], date(2026, 12, 1), 90)
        with self.assertRaises(ValueError):
            _group_events([{"day": 0, "type": "message", "text": "x"}], date(2026, 12, 1), 90)
        self.assertEqual(list(_group_events([{"day": 90, "type": "message", "text": "x"}], date(2026, 12, 1), 90)), [90])

    def test_full_runs_match_ground_truth(self):
        """Run both 90-day scenarios with scripted decisions and no LLM: every check of
        `simulation.evaluation.check_run` must pass. OCR is replaced by the text each scan was drawn from,
        so this test needs neither Tesseract nor Ollama (they are tested separately)."""
        generate_documents.generate(manifest_path=None)  # the scenarios upload these files
        truth = read_json(DATA / "references" / "expected_results.json")
        with tempfile.TemporaryDirectory() as temp, \
                patch("penny.documents.ingestion.extract._extract_pdf_with_ocr", side_effect=ocr_from_lines()):
            for pid in PROFILES:
                with self.subTest(pid):
                    config = build_scenarios.config_for(pid)
                    config["paths"]["output"] = str(Path(temp) / f"runs_{pid}")
                    config_file = Path(temp) / f"config_{pid}.yml"
                    config_file.write_text(yaml.safe_dump(config), encoding="utf-8")
                    with patch("sys.stdout", io.StringIO()):
                        run_dir = run(config_file, agent_factory=lambda *_: None,
                                      decider_factory=lambda *_: ScriptedDecision())
                    report = check_run.check_run(run_dir, truth)
                    failed = [c for c in report["checks"] if c["status"] == "FAIL"]
                    self.assertFalse(failed, json.dumps(failed, ensure_ascii=False)[:2000])
                    savings_check = next(c for c in report['checks'] if c['check'] == 'savings')
                    self.assertEqual(savings_check['status'], 'PASS')
                    self.assertEqual(savings_check['evidence']['actions'], 4)
                    events = read_json(run_dir / 'events.json')
                    savings_notifications = [ident for event in events if event['type'] == 'proactive_wake'
                                             for ident in (event.get('response', {}).get('selected_ids') or [])
                                             if ident.startswith('savings:proposal:')]
                    self.assertTrue(savings_notifications)
                    self.assertEqual(len(savings_notifications), len(set(savings_notifications)))
                    self.assertTrue(report["scripted_decisions"])
                    self.assertEqual(report["last_day"], 90)


if __name__ == "__main__":
    unittest.main()
