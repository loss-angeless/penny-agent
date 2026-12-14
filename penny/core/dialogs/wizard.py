"""A resumable initial setup, independent of the language model."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import json
from zoneinfo import ZoneInfo
from datetime import datetime

from penny.bank.client import call_bank, connect_bank
from penny.core.config import resolve
from penny.storage.db import PennyDB
from revoloot.bootstrap import create_bank


def today():
    return datetime.now(ZoneInfo("Europe/Rome")).date()


def cents(text):
    # Use Decimal so we can reject fractions of a cent without float rounding.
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
        # Save the current step so setup can resume after a restart.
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
            self.data.update(employment=text, income=None, step="source")
        elif step == "source":
            if text.lower() == "revoloot":
                try:
                    await self.setup_revoloot()
                except Exception as exc:
                    return f"Could not set up Revoloot: {type(exc).__name__}. Check the bank configuration and try again."
                self.data.update(source="revoloot", step="income_confirm")
            else:
                return "Connect Revoloot to continue."
        elif step == "income_confirm":
            try:
                amount = self.data.get("detected_income") if text.lower() in ("confirm", "yes") else cents(text)
                if amount is None or amount < 0:
                    raise ValueError("Enter a non-negative monthly income in EUR.")
                db = PennyDB(self.session.database)
                try:
                    with db.connection:
                        db.connection.execute("UPDATE profiles SET expected_monthly_income_cents=? WHERE profile_id=(SELECT profile_id FROM accounts WHERE account_id=?)", (amount, self.account_id))
                finally:
                    db.close()
                self.data.update(income=amount, step="done")
            except ValueError as exc:
                return str(exc)
        self.save()
        return self.prompt()

    def prompt(self):
        return {
            "name": "Welcome to Penny! What is your name?",
            "employment": "What is your employment type?",
            "source": "Connect your bank: enter Revoloot.",
            "income_confirm": (f"Latest recognized salary: {self.data['detected_income'] / 100:.2f} EUR. Enter confirm or a different monthly income in EUR." if self.data.get('detected_income') is not None else "No salary was recognized. Enter your monthly income in EUR."),
            "done": "Setup complete. You can now ask Penny about your account.",
        }[self.data["step"]]

    def profile(self, profile_id):
        return {"profile": {"profile_id": profile_id, "name": self.data["name"],
                "employment_type": self.data["employment"], "expected_monthly_income_cents": self.data["income"]}}

    async def setup_revoloot(self):
        # Create the session's mock bank once, then read it through MCP.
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
            # Suggest the most recent salary from the last year for confirmation.
            try:
                history_start = today().replace(year=today().year - 1)
            except ValueError:
                history_start = today().replace(year=today().year - 1, day=28)
            salary = [row for row in rows if row.get('kind') == 'income' and row.get('category') == 'salary'
                      and history_start.isoformat() <= row['posted_at'] <= today().isoformat()]
            self.data['detected_income'] = max(salary, key=lambda row: (row['posted_at'], row['transaction_id']))['amount_cents'] if salary else None
            db.initialize_ledger(self.profile(account["profile_id"]), account, rows, "mock_bank")
            (self.session.path / "bank_sync.json").write_text(json.dumps({"date": today().isoformat()}), encoding="utf-8")
        finally:
            db.close()
