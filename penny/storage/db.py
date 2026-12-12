"""Basic SQLite access, independent of Telegram and the model.

Each instance has its own connection; the caller must close it.
Transaction ranges are [start_date, end_date).
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from importlib.resources import files
from pathlib import Path
import sqlite3
from uuid import uuid4

from penny.storage.contracts import load_categories, validate_document, validate_transaction
from penny.storage.migrations import migrate_document_payment_status


class PennyDB:
    def __init__(self, path: str | Path = ":memory:"):
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        migrate_document_payment_status(self.connection)
        if self.connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accounts'").fetchone():
            self._ensure_savings_table()

    def _ensure_savings_table(self) -> None:
        self.connection.execute("""CREATE TABLE IF NOT EXISTS savings_transfers (
            transfer_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES accounts(account_id),
            posted_at TEXT NOT NULL,
            amount_cents INTEGER NOT NULL CHECK(amount_cents != 0)
        )""")
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def initialize(self) -> None:
        schema = files("penny.resources").joinpath("schema.sql").read_text(encoding="utf-8")
        self.connection.executescript(schema)
        self._ensure_savings_table()
        migrate_document_payment_status(self.connection)
        categories = load_categories()
        with self.connection:
            self.connection.executemany(
                "INSERT OR IGNORE INTO categories(category, label, type) VALUES (:category, :label, :type)",
                categories,
            )

    def create_profile(self, profile_data: dict, account: dict) -> None:
        """Store a profile and its initial settings in one transaction."""
        tables = (
            ("settings", ("profile_id", "telegram_chat_id", "report_frequency_days",
                          "warning_threshold_pct", "critical_threshold_pct", "notifications_enabled")),
            ("budgets", ("budget_id", "profile_id", "month", "category", "limit_cents")),
        )

        with self.connection:
            self.connection.execute(
                "INSERT INTO profiles VALUES (:profile_id, :name, :employment_type, :expected_monthly_income_cents)",
                profile_data["profile"],
            )
            self.connection.execute(
                "INSERT INTO accounts VALUES (:account_id, :profile_id, :opening_balance_cents, :currency)",
                account,
            )

            for table, columns in tables:
                values = profile_data.get(table, [])
                if isinstance(values, dict):
                    values = [values]

                names = ", ".join(columns)
                placeholders = ", ".join(f":{column}" for column in columns)
                for item in values:
                    self.connection.execute(
                        f"INSERT INTO {table} ({names}) VALUES ({placeholders})", item
                    )

    def get_account_info(self, account_id: str) -> dict:
        row = self.connection.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,)).fetchone()

        if row is None:
            raise ValueError(f"Unknown account: {account_id}")

        return dict(row)

    def initialize_ledger(self, profile_data: dict, account: dict, rows: list[dict], channel: str) -> None:
        """Set up the initial ledger atomically, including a safe retry after a failed wizard."""
        if channel not in ("csv", "mock_bank"):
            raise ValueError("Invalid initial import channel")
        rows = [validate_transaction(row) for row in rows]
        if any(row["account_id"] != account["account_id"] for row in rows):
            raise ValueError("Transactions do not match the account")

        profile = profile_data["profile"]
        with self.connection:
            existing = self.connection.execute("SELECT * FROM accounts WHERE account_id = ?", (account["account_id"],)).fetchone()
            if existing is None:
                self.connection.execute("INSERT INTO profiles VALUES (:profile_id,:name,:employment_type,:expected_monthly_income_cents)", profile)
                self.connection.execute("INSERT INTO accounts VALUES (:account_id,:profile_id,:opening_balance_cents,:currency)", account)
            else:
                saved = self.connection.execute("SELECT * FROM profiles WHERE profile_id = ?", (existing["profile_id"],)).fetchone()
                related = (
                    self.connection.execute("SELECT COUNT(*) FROM transactions WHERE account_id = ?", (account["account_id"],)).fetchone()[0]
                    + self.connection.execute("SELECT COUNT(*) FROM import_batches WHERE account_id = ?", (account["account_id"],)).fetchone()[0]
                    + self.connection.execute("SELECT COUNT(*) FROM documents WHERE profile_id = ?", (account["profile_id"],)).fetchone()[0]
                    + self.connection.execute("SELECT COUNT(*) FROM budgets WHERE profile_id = ?", (account["profile_id"],)).fetchone()[0]
                )
                if saved is None or dict(saved) != profile or existing["profile_id"] != account["profile_id"] or related:
                    raise ValueError("The account already contains data; its initial setup cannot be replaced")
                self.connection.execute("UPDATE accounts SET opening_balance_cents = ?, currency = ? WHERE account_id = ?",
                                        (account["opening_balance_cents"], account["currency"], account["account_id"]))

            for row in rows:
                columns = tuple(row)
                self.connection.execute(f"INSERT INTO transactions ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", tuple(row.values()))
            self.connection.execute(
                "INSERT INTO import_batches(batch_id, account_id, channel, imported_at, status) VALUES (?, ?, ?, ?, ?)",
                (str(uuid4()), account["account_id"], channel, datetime.now(timezone.utc).isoformat(), "completed"),
            )

    def get_balance(self, account_id: str) -> dict:
        account = self.get_account_info(account_id)
        total = self.connection.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) FROM transactions WHERE account_id = ? AND source NOT IN ('csv','json')", (account_id,)
        ).fetchone()[0]

        saved = self.connection.execute(
            'SELECT COALESCE(SUM(amount_cents), 0) FROM savings_transfers WHERE account_id=?', (account_id,)
        ).fetchone()[0]
        return {
            "account_id": account_id,
            "balance_cents": account["opening_balance_cents"] + total - saved,
            "currency": account["currency"],
        }

    def import_savings_transfers(self, account_id: str, rows: list[dict]) -> None:
        """Synchronize verified bank transfers without treating them as expenses."""
        self.get_account_info(account_id)
        with self.connection:
            for row in rows:
                if set(row) != {'transfer_id', 'account_id', 'posted_at', 'amount_cents'}:
                    raise ValueError('Invalid savings transfer fields')
                if (not isinstance(row['transfer_id'], str) or not row['transfer_id'].strip()
                    or row['account_id'] != account_id or type(row['amount_cents']) is not int
                    or row['amount_cents'] == 0):
                    raise ValueError('Invalid savings transfer')
                try:
                    if date.fromisoformat(row['posted_at']).isoformat() != row['posted_at']:
                        raise ValueError
                except (TypeError, ValueError) as exc:
                    raise ValueError('Invalid savings transfer date') from exc
                existing = self.connection.execute('SELECT * FROM savings_transfers WHERE transfer_id=?',
                                                   (row['transfer_id'],)).fetchone()
                if existing:
                    if dict(existing) != row:
                        raise ValueError('Savings transfer ID collision')
                else:
                    self.connection.execute('INSERT INTO savings_transfers VALUES (:transfer_id,:account_id,:posted_at,:amount_cents)', row)

    def get_transactions(self, account_id: str, start_date: str, end_date: str, category: str | None = None) -> list[dict]:
        self.get_account_info(account_id)

        for value in (start_date, end_date):
            try:
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise ValueError("Dates must be YYYY-MM-DD") from exc

        if start_date >= end_date:
            raise ValueError("start_date must be before end_date")

        if category is not None and not self.connection.execute(
            "SELECT 1 FROM categories WHERE category = ?", (category,)
        ).fetchone():
            raise ValueError(f"Unknown category: {category}")

        sql = "SELECT * FROM transactions WHERE account_id = ? AND posted_at >= ? AND posted_at < ?"
        params = [account_id, start_date, end_date]

        if category is not None:
            sql += " AND category = ?"
            params.append(category)

        sql += " ORDER BY posted_at, transaction_id"
        return [dict(row) for row in self.connection.execute(sql, params)]

    def import_transactions(self, account_id: str, rows: list[dict], channel: str) -> dict:
        """Import valid rows and report ID collisions with different data.

        Exact duplicates are skipped. Amount or date alone does not identify a duplicate.
        The import channel does not change the transaction source.
        """
        if channel not in ("csv", "json", "mock_bank"):
            raise ValueError("Invalid import channel")

        self.get_account_info(account_id)
        imported = skipped = 0
        errors = []

        with self.connection:
            for index, value in enumerate(rows, 1):
                try:
                    row = validate_transaction(value)
                    if row["account_id"] != account_id:
                        raise ValueError("account_id does not match the requested account")
                    if channel == 'mock_bank' and row['source'] != 'mock_bank':
                        raise ValueError('Bank transaction must have mock_bank source')

                    matches = self.connection.execute(
                        "SELECT * FROM transactions WHERE transaction_id = ? OR (account_id = ? AND external_id = ?)",
                        (row["transaction_id"], account_id, row["external_id"]),
                    ).fetchall()

                    if matches:
                        # An external identity may be re-exported with a different internal ID.
                        comparable = lambda item: {k: v for k, v in item.items() if k != "transaction_id"}
                        if len(matches) == 1 and (dict(matches[0]) == row or (
                            row["external_id"] and comparable(dict(matches[0])) == comparable(row)
                        )):
                            skipped += 1
                            continue
                        raise ValueError("ID collision with different data")

                    columns = tuple(row)
                    self.connection.execute(
                        f"INSERT INTO transactions ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
                        tuple(row.values()),
                    )
                    imported += 1
                except (ValueError, TypeError, sqlite3.IntegrityError) as exc:
                    errors.append({"row": index, "error": str(exc)})

            self.connection.execute(
                "INSERT INTO import_batches(batch_id, account_id, channel, imported_at, status) VALUES (?, ?, ?, ?, ?)",
                (str(uuid4()), account_id, channel, datetime.now(timezone.utc).isoformat(),
                 "partial" if errors else "completed"),
            )

        return {"imported": imported, "skipped_duplicates": skipped, "errors": errors}

    def save_document(self, document: dict) -> None:
        """Save validated metadata without creating bank transactions."""
        row = validate_document(document)
        if row["payment_status"] != "unknown":
            raise ValueError("New documents must start with unknown payment status")
        columns = tuple(row)
        with self.connection:
            self.connection.execute(
                f"INSERT INTO documents ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
                tuple(row.values()),
            )

    def get_document(self, document_id: str) -> dict | None:
        row = self.connection.execute("SELECT * FROM documents WHERE document_id = ?", (document_id,)).fetchone()
        return dict(row) if row else None
