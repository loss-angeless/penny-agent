"""Shared entry point for Telegram and simulation adapters."""
import csv
from pathlib import Path
from penny.bank.ingestion import read_transactions

class PennyService:
    def __init__(self, db, account_id, document_pipeline=None):
        self.db = db
        self.account_id = account_id
        self.document_pipeline = document_pipeline
        self.current_date = None

    def handle_message(self, text):
        if text.strip() == "/balance":
            try:
                self.db.get_account_info(self.account_id)
            except ValueError:
                return {"type": "setup_required", "text": "Set up a profile before checking the balance."}
            return {"type": "balance", **self.db.get_balance(self.account_id)}
        if text.strip() in ("/help", "/menu"):
            from penny.core.dialogs.preferences import MENU
            return {"type": "help", "text": MENU}
        if text.strip() == "/start":
            from penny.core.dialogs.preferences import MENU
            return {"type": "help", "text": "Hello, I'm Penny!\n\n" + MENU}
        return {"type": "unsupported", "text": "The conversational agent is not connected yet."}

    def handle_file(self, path):
        # Cash files and documents use different validation and storage paths.
        path = Path(path)
        if path.suffix.lower() in (".csv", ".json"):
            try:
                self.db.get_account_info(self.account_id)
            except ValueError:
                return {"type": "setup_required", "text": "Set up a profile before importing transactions."}
            try:
                rows, channel = read_transactions(path)
            except (OSError, UnicodeError, ValueError, TypeError, KeyError, csv.Error) as exc:
                return {"type": "import_error", "text": f"Could not read the transaction file: {type(exc).__name__}."}
            # User uploads after setup are cash expenses, independent of any
            # source value included in a bank export.
            for row in rows:
                if not isinstance(row, dict):
                    return {"type": "import_error", "text": "Cash imports must contain transaction objects."}
                row['source'] = channel
                if row.get('kind') != 'expense':
                    return {"type": "import_error", "text": "Cash imports may contain expenses only."}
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
        """Expose the simulation's current day to service adapters."""
        self.current_date = current_date
        return {"date": current_date.isoformat()}
