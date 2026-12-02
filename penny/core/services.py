"""Shared entry point for Telegram and simulation adapters."""
from pathlib import Path
from penny.bank.ingestion import read_transactions

class PennyService:
    def __init__(self, db, account_id, document_pipeline=None):
        self.db = db
        self.account_id = account_id
        self.document_pipeline = document_pipeline
        self.current_date = None

    def handle_message(self, text):
        if text.strip() in ("/balance", "/saldo"):
            try:
                self.db.get_account_info(self.account_id)
            except ValueError:
                return {"type": "setup_required", "text": "Set up a profile before checking the balance."}
            return {"type": "balance", **self.db.get_balance(self.account_id)}
        if text.strip() in ("/start", "/help"):
            return {"type": "help", "text": "Available commands: /balance, /help. Profile setup is not available yet."}
        return {"type": "unsupported", "text": "The conversational agent is not connected yet."}

    def handle_file(self, path):
        path = Path(path)
        if path.suffix.lower() in (".csv", ".json"):
            try:
                self.db.get_account_info(self.account_id)
            except ValueError:
                return {"type": "setup_required", "text": "Set up a profile before importing transactions."}
            rows, channel = read_transactions(path)
            return {"type": "import", **self.db.import_transactions(self.account_id, rows, channel)}
        if self.document_pipeline is not None:
            profile_id = self.db.get_account_info(self.account_id)["profile_id"]
            return self.document_pipeline.propose(path, profile_id)
        return {"type": "unsupported_document", "text": "The document pipeline is not connected yet."}

    def confirm_document(self, document_id, corrections):
        """Apply a user's review through the document pipeline, when available."""
        if self.document_pipeline is None:
            return {"type": "unsupported_document", "text": "The document pipeline is not connected yet."}
        return self.document_pipeline.confirm(document_id, corrections)

    def get_document(self, document_id):
        return self.db.get_document(document_id)

    def handle_day(self, current_date):
        """Daily hook for the shared scheduler; no periodic jobs are connected yet."""
        self.current_date = current_date
        return {"type": "scheduler_unavailable", "date": current_date.isoformat()}
