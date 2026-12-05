import unittest
from unittest.mock import patch

from penny.documents.classify import classify_transaction, correct_transaction_category


class DocumentClassificationTests(unittest.TestCase):
    def test_classifies_at_least_fifteen_descriptions(self):
        known_rules = {
            "Gas Demo": "utilities",
            "Conad": "groceries",
            "Fuel Station Demo": "transport",
            "Client Alfa Srl": "salary",
        }
        cases = [
            ("Monthly rent payment", "Landlord", "housing", False),
            ("Weekly supermarket groceries", None, "groceries", False),
            ("Electricity bill", None, "utilities", False),
            ("Bus pass renewal", None, "transport", False),
            ("Medicine from the pharmacy", None, "health", False),
            ("Monthly Netflix subscription", None, "subscriptions", False),
            ("Cinema tickets", None, "leisure", False),
            ("Clothing purchase", None, "shopping", False),
            ("Monthly salary", None, "salary", False),
            ("Bank interest income", None, "other_income", False),
            ("Gas service payment", "Gas Demo", "utilities", False),
            ("Food purchase", "Conad", "groceries", False),
            ("Fuel purchase", "Fuel Station Demo", "transport", False),
            ("Client payment", "Client Alfa Srl", "salary", False),
            ("Miscellaneous transaction", "Unknown Shop", "other", True),
            ("Fuel and groceries", None, "other", True),
            ("Gas payment", None, "other", True),
        ]

        for description, merchant, category, needs_review in cases:
            with self.subTest(description=description):
                self.assertEqual(
                    classify_transaction(description, merchant, known_rules),
                    {"category": category, "needs_review": needs_review},
                )

    def test_unknown_merchant_rule_category_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown category"):
            classify_transaction("purchase", "Store", {"Store": "not_a_category"})

    def test_category_correction_preserves_amount_and_dates(self):
        transaction = {
            "transaction_id": "tx-1",
            "amount_cents": -1250,
            "posted_at": "2026-12-01",
            "category": "other",
            "kind": "expense",
        }

        corrected = correct_transaction_category(transaction, "groceries")

        self.assertEqual(corrected["category"], "groceries")
        self.assertEqual(corrected["amount_cents"], transaction["amount_cents"])
        self.assertEqual(corrected["posted_at"], transaction["posted_at"])
        self.assertEqual(transaction["category"], "other")
        self.assertEqual(
            set(corrected).difference({"category"}),
            set(transaction).difference({"category"}),
        )

    def test_category_correction_validates_shared_vocabulary_and_kind(self):
        transaction = {"kind": "expense", "amount_cents": -100, "category": "other"}
        with self.assertRaisesRegex(ValueError, "Unknown category"):
            correct_transaction_category(transaction, "unknown")
        with self.assertRaisesRegex(ValueError, "invalid for transaction kind"):
            correct_transaction_category(transaction, "salary")

    def test_classification_resolves_categories_from_the_shared_italian_vocabulary(self):
        italian_categories = [
            {"category": "stipendio", "type": "income"},
            {"category": "utenze", "type": "expense"},
            {"category": "alimentari", "type": "expense"},
            {"category": "altro", "type": "expense"},
        ]

        with patch("penny.documents.classify.load_categories", return_value=italian_categories):
            known = classify_transaction("utility payment", "Gas Demo", {"Gas Demo": "utenze"})
            keyword = classify_transaction("Electricity bill", None)
            fallback = classify_transaction("Unknown transaction", None)

        self.assertEqual(known, {"category": "utenze", "needs_review": False})
        self.assertEqual(keyword, {"category": "utenze", "needs_review": False})
        self.assertEqual(fallback, {"category": "altro", "needs_review": True})


if __name__ == "__main__":
    unittest.main()
