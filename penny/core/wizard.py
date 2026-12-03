"""A resumable initial setup, independent of the language model."""
import csv
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo
from datetime import datetime

from penny.bank.client import call_bank, connect_bank
from penny.core.config import resolve
from penny.core.contracts import validate_transaction
from penny.core.db import PennyDB
from revoloot.bootstrap import create_bank


def today():
    return datetime.now(ZoneInfo("Europe/Rome")).date()


def cents(text):
    try:
        value = Decimal(text.replace(",", ".")) * 100
        if not value.is_finite() or value != value.to_integral_value():
            raise ValueError
        return int(value)
    except (InvalidOperation, ValueError):
        raise ValueError("Enter an amount in euros, such as 1250.50.")


class Wizard:
    def __init__(self, session, account_id, config):
        self.session = session
        self.account_id = account_id
        self.config = config
        self.path = session.path / "wizard.json"
        self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {"step": "name"}

    def save(self):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        temp.replace(self.path)

    @property
    def done(self):
        return self.data["step"] == "done"

    async def message(self, text):
        text = text.strip()
        step = self.data["step"]
        if text in ("/start", "/help"):
            return self.prompt()
        if step == "name":
            if not text:
                return "Please enter your name."
            self.data.update(name=text, step="employment")
        elif step == "employment":
            if not text:
                return "Please enter your employment type."
            self.data.update(employment=text, step="income")
        elif step == "income":
            try:
                amount = None if text.lower() == "skip" else cents(text)
                if amount is not None and amount < 0:
                    raise ValueError("Income cannot be negative.")
            except ValueError as exc:
                return str(exc)
            self.data.update(income=amount, step="source")
        elif step == "source":
            if text.lower() == "revoloot":
                try:
                    await self.setup_revoloot()
                except Exception as exc:
                    return f"Could not set up Revoloot: {type(exc).__name__}. Check the bank configuration and try again."
                self.data.update(source="revoloot", step="done")
            elif text.lower() == "csv":
                self.data.update(source="csv", step="csv")
            else:
                return "Choose Revoloot or CSV."
        elif step == "csv_confirm":
            if text.lower() == "retry":
                self.data.update(step="csv")
            elif text.lower() == "continue":
                self.data.update(step="balance")
            else:
                return "Reply continue to use valid rows, or retry to upload another CSV."
        elif step == "balance":
            try:
                balance = cents(text)
                self.setup_csv(balance)
            except ValueError as exc:
                return str(exc)
            except sqlite3.Error:
                return "The import could not be completed. Your previous data was not changed."
            self.data.update(step="done")
        self.save()
        return self.prompt()

    def prompt(self):
        return {
            "name": "Welcome to Penny! What is your name?",
            "employment": "What is your employment type?",
            "income": "What is your expected monthly income in EUR? Enter skip if unknown.",
            "source": "Choose your transaction source: Revoloot or CSV.",
            "csv": "Upload a CSV using Penny's transaction format.",
            "csv_confirm": "Reply continue to use valid rows, or retry to upload another CSV.",
            "balance": "What is your current account balance in EUR?",
            "done": "Setup complete. You can now ask Penny about your account.",
        }[self.data["step"]]

    def profile(self, profile_id):
        return {"profile": {"profile_id": profile_id, "name": self.data["name"],
                "employment_type": self.data["employment"], "expected_monthly_income_cents": self.data["income"]}}

    async def setup_revoloot(self):
        bank_config = self.config["bank"]
        bank_path = self.session.path / "bank.db"
        profile_path = resolve(bank_config["profile"])
        history_path = resolve(bank_config["history"])
        seed = json.loads(profile_path.read_text(encoding="utf-8"))
        account = seed["account"]
        if account["account_id"] != self.account_id:
            raise ValueError("Configured bank account does not match the session")
        if not bank_path.exists():
            create_bank(bank_path, profile_path, history_path, today())
        db = PennyDB(self.session.database)
        try:
            async with connect_bank(bank_path) as bank:
                bank_account = await call_bank(bank, "get_account_info", {"account_id": self.account_id})
                response = await call_bank(bank, "get_transactions", {
                    "account_id": self.account_id, "start_date": "0001-01-01",
                    "end_date": (today() + timedelta(days=1)).isoformat(),
                })
                rows = response.get("result")
                if bank_account != account or not isinstance(rows, list):
                    raise ValueError("Bank data does not match the configured account")
            db.initialize_ledger(self.profile(account["profile_id"]), account, rows, "mock_bank")
            (self.session.path / "bank_sync.json").write_text(json.dumps({"date": today().isoformat()}), encoding="utf-8")
        finally:
            db.close()

    def receive_csv(self, path):
        if self.data["step"] != "csv":
            return self.prompt()
        valid, errors, seen = [], [], set()
        with Path(path).open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
                return "Invalid CSV header. Please upload a corrected file."
            for number, row in enumerate(reader, 2):
                try:
                    row["amount_cents"] = int(row["amount_cents"])
                    for key in ("merchant", "external_id"):
                        row[key] = row[key] or None
                    row = validate_transaction(row)
                    if row["account_id"] != self.account_id or date.fromisoformat(row["posted_at"]) > today():
                        raise ValueError("wrong account or future date")
                    identity = (row["transaction_id"], row["external_id"])
                    if row["transaction_id"] in seen or (row["external_id"] and row["external_id"] in seen):
                        raise ValueError("duplicate identity")
                    seen.update(value for value in identity if value)
                    valid.append(row)
                except (KeyError, ValueError, TypeError) as exc:
                    errors.append({"row": number, "error": str(exc)})
        if not valid:
            return f"No valid transactions found. {len(errors)} rows were rejected. Upload a corrected CSV."
        self.data.update(rows=valid, rejected=errors, step="csv_confirm" if errors else "balance")
        self.save()
        return f"Found {len(valid)} valid rows and rejected {len(errors)} rows. " + self.prompt()

    def setup_csv(self, balance):
        rows = self.data["rows"]
        profile_id = self.account_id
        account = {"account_id": self.account_id, "profile_id": profile_id,
                   "opening_balance_cents": balance - sum(row["amount_cents"] for row in rows), "currency": "EUR"}
        db = PennyDB(self.session.database)
        try:
            db.initialize_ledger(self.profile(profile_id), account, rows, "csv")
        finally:
            db.close()
        self.data.pop("rows", None)
