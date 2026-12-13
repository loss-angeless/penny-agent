import unittest
from datetime import date

from penny.documents.records.queries import (
    get_document_info,
    get_latest_bill,
    get_upcoming_document_deadlines,
)


class DocumentQueryTests(unittest.TestCase):
    def setUp(self):
        self.documents = [
            {
                "document_id": "gas-old",
                "document_type": "bill",
                "service_type": "gas",
                "issue_date": "2026-10-10",
                "due_date": "2026-12-01",
                "status": "confirmed",
            },
            {
                "document_id": "gas-latest",
                "document_type": "bill",
                "service_type": "gas",
                "issue_date": "2026-11-10",
                "due_date": "2026-12-07",
                "status": "confirmed",
                "amount_cents": 9600,
            },
            {
                "document_id": "electricity",
                "document_type": "bill",
                "service_type": "electricity",
                "issue_date": "2026-11-12",
                "due_date": "2026-12-05",
                "status": "confirmed",
            },
            {
                "document_id": "pending",
                "document_type": "bill",
                "service_type": "gas",
                "issue_date": "2026-12-01",
                "due_date": "2026-12-06",
                "status": "pending_review",
            },
            {
                "document_id": "rejected",
                "document_type": "bill",
                "service_type": "gas",
                "issue_date": "2026-12-02",
                "due_date": "2026-12-07",
                "status": "rejected",
            },
            {
                "document_id": "invalid-status",
                "document_type": "bill",
                "service_type": "gas",
                "issue_date": "2026-12-03",
                "due_date": "2026-12-07",
                "status": None,
            },
        ]

    def test_latest_bill_matches_utility_and_ignores_unconfirmed_documents(self):
        latest = get_latest_bill(self.documents, " GAS ")

        self.assertEqual(latest["document_id"], "gas-latest")
        self.assertEqual(latest["amount_cents"], 9600)
        self.assertIsNone(get_latest_bill(self.documents, "water"))

    def test_upcoming_deadlines_include_window_boundaries_and_sort_by_date(self):
        upcoming = get_upcoming_document_deadlines(
            self.documents, date(2026, 12, 5), 2
        )

        self.assertEqual(
            [document["document_id"] for document in upcoming],
            ["electricity", "gas-latest"],
        )

    def test_document_info_returns_copy_and_hides_unconfirmed_documents(self):
        result = get_document_info(self.documents, "gas-latest")

        self.assertEqual(result["amount_cents"], 9600)
        result["amount_cents"] = 1
        self.assertEqual(self.documents[1]["amount_cents"], 9600)
        self.assertIsNone(get_document_info(self.documents, "pending"))
        self.assertIsNone(get_document_info(self.documents, "missing"))

    def test_documents_without_status_are_available_for_simulation_data(self):
        document = {"document_id": "synthetic", "issue_date": "2026-11-01"}

        self.assertEqual(get_document_info([document], "synthetic"), document)

    def test_rejects_invalid_query_arguments_and_dates(self):
        with self.assertRaises(ValueError):
            get_latest_bill(self.documents, " ")
        with self.assertRaises(ValueError):
            get_upcoming_document_deadlines(self.documents, "2026-02-30", 7)
        with self.assertRaises(ValueError):
            get_upcoming_document_deadlines(self.documents, "2026-12-05", -1)
        with self.assertRaises(ValueError):
            get_document_info(self.documents, "")


if __name__ == "__main__":
    unittest.main()
