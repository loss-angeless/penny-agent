import unittest
from unittest.mock import patch

from penny.documents.ingestion.parse import detect_document_type, extract_fields


class DocumentParsingTests(unittest.TestCase):
    def test_extracts_proposed_exchange_fields_from_utility_bill(self):
        text = """BOLLETTA GAS
Gas Demo
Importo totale da pagare: EUR 96,00
Data emissione: 10/11/2026
Scadenza pagamento: 10/12/2026
Periodo di competenza: 01/09/2026 - 31/10/2026
"""

        self.assertEqual(detect_document_type(text), "bill")
        result = extract_fields(text)

        self.assertEqual(result["document_type"], "bill")
        self.assertEqual(result["vendor"], "Gas Demo")
        self.assertEqual(result["amount_cents"], 9600)
        self.assertEqual(result["issue_date"], "2026-11-10")
        self.assertEqual(result["due_date"], "2026-12-10")
        self.assertEqual(result["billing_period_start"], "2026-09-01")
        self.assertEqual(result["billing_period_end"], "2026-10-31")
        self.assertEqual(result["service_type"], "gas")
        self.assertEqual(result["category"], "utilities")
        self.assertFalse(result["needs_confirmation"])

    def test_extracts_receipt_and_handles_european_amount(self):
        text = """SCONTRINO FISCALE
Supermarket Demo
Data: 05/12/2026
TOTALE: 1.234,56 EUR
"""

        self.assertEqual(detect_document_type(text), "receipt")
        result = extract_fields(text)

        self.assertEqual(result["vendor"], "Supermarket Demo")
        self.assertEqual(result["amount_cents"], 123456)
        self.assertEqual(result["issue_date"], "2026-12-05")
        self.assertEqual(result["category"], "groceries")
        self.assertFalse(result["needs_confirmation"])

    def test_missing_and_ambiguous_fields_require_confirmation(self):
        missing = extract_fields(
            "BILL\nGas Demo\nTotal: 96.00 EUR\nIssue date: 2026-11-10"
        )
        ambiguous = extract_fields(
            "INVOICE\nVendor: Demo\nInvoice date: 2026-11-10\n"
            "Total: 96.00 EUR\nTotal: 98.00 EUR"
        )

        self.assertTrue(missing["needs_confirmation"])
        self.assertIn("due_date", missing["missing_fields"])
        self.assertIsNone(missing["due_date"])
        self.assertTrue(ambiguous["needs_confirmation"])
        self.assertIn("amount_cents", ambiguous["ambiguous_fields"])
        self.assertIsNone(ambiguous["amount_cents"])

    def test_unknown_type_and_invalid_type_are_not_silently_assumed(self):
        result = extract_fields("Demo Store\nTotal: 12.00 EUR")

        self.assertEqual(result["document_type"], "unknown")
        self.assertTrue(result["needs_confirmation"])
        self.assertIn("document_type", result["missing_fields"])
        self.assertEqual(detect_document_type("A document with no clear type"), "unknown")
        with self.assertRaises(ValueError):
            extract_fields("text", "bank_statement")

    def test_detects_invoice_before_bill_when_both_terms_appear(self):
        self.assertEqual(
            detect_document_type("Invoice for monthly utility bill"),
            "invoice",
        )

    def test_uses_category_codes_from_the_shared_italian_vocabulary(self):
        italian_categories = [
            {"category": "utenze", "type": "expense"},
            {"category": "alimentari", "type": "expense"},
        ]
        text = """BOLLETTA GAS
Gas Demo
Totale: 96,00 EUR
Data emissione: 10/11/2026
Scadenza: 10/12/2026
"""

        with patch("penny.documents.ingestion.parse.load_categories", return_value=italian_categories):
            result = extract_fields(text)

        self.assertEqual(result["category"], "utenze")


if __name__ == "__main__":
    unittest.main()
