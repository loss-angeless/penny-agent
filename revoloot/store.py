"""SQLite storage for the mock bank, separate from Penny's own database."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
import sqlite3

from penny.storage.contracts import load_categories, validate_transaction


class MockBankStore:
    """Store bank transactions and expose only those visible on the bank clock."""

    def __init__(self, path: str | Path):
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        if self.connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accounts'").fetchone():
            self._ensure_savings_table()

    def _ensure_savings_table(self):
        self.connection.execute("""CREATE TABLE IF NOT EXISTS savings_transfers (
            transfer_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES accounts(account_id),
            posted_at TEXT NOT NULL,
            amount_cents INTEGER NOT NULL CHECK(amount_cents != 0)
        )""")
        self.connection.commit()

    def close(self):
        self.connection.close()

    def initialize(self, account: dict, current_date: date):
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                account_id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL,
                opening_balance_cents INTEGER NOT NULL,
                currency TEXT NOT NULL CHECK(currency = 'EUR')
            );
            CREATE TABLE IF NOT EXISTS transactions (
                transaction_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL REFERENCES accounts(account_id),
                posted_at TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,
                currency TEXT NOT NULL,
                description TEXT NOT NULL,
                merchant TEXT,
                category TEXT,
                kind TEXT NOT NULL,
                source TEXT NOT NULL,
                external_id TEXT,
                UNIQUE(account_id, external_id)
            );
            CREATE INDEX IF NOT EXISTS bank_account_date ON transactions(account_id, posted_at);
            CREATE TABLE IF NOT EXISTS clock (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                current_date TEXT NOT NULL
            );
        """)
        with self.connection:
            self.connection.execute(
                "INSERT INTO accounts VALUES (:account_id, :profile_id, :opening_balance_cents, :currency)",
                account,
            )
            self.connection.execute("INSERT INTO clock VALUES (1, ?)", (current_date.isoformat(),))
        self._ensure_savings_table()

    def set_date(self, current_date: date):
        current = self.current_date()
        if current_date < current:
            raise ValueError(f"The mock bank clock cannot move backwards: {current_date} < {current}")
        with self.connection:
            self.connection.execute("UPDATE clock SET current_date = ? WHERE id = 1", (current_date.isoformat(),))

    def current_date(self) -> date:
        row = self.connection.execute('SELECT "current_date" FROM clock WHERE id = 1').fetchone()
        if row is None:
            raise ValueError("The mock bank has not been initialized")
        return date.fromisoformat(row[0])

    def add_transactions(self, account_id: str, rows: list[dict]):
        """Add validated transactions atomically, accepting exact duplicates."""
        self.get_account_info(account_id)
        rows = [validate_transaction(row) for row in rows]
        added = skipped = 0

        with self.connection:
            for row in rows:
                if row["account_id"] != account_id:
                    raise ValueError("Transaction does not belong to the bank account")
                if row['source'] != 'mock_bank':
                    raise ValueError('Bank transactions must have mock_bank source')

                matches = self.connection.execute(
                    "SELECT * FROM transactions WHERE transaction_id = ? OR (account_id = ? AND external_id = ?)",
                    (row["transaction_id"], account_id, row["external_id"]),
                ).fetchall()
                if matches:
                    if len(matches) == 1 and dict(matches[0]) == row:
                        skipped += 1
                        continue
                    raise ValueError("Bank transaction ID collision with different data")

                columns = tuple(row)
                self.connection.execute(
                    f"INSERT INTO transactions ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
                    tuple(row.values()),
                )
                added += 1

        return {"imported": added, "skipped_duplicates": skipped, "errors": []}

    def get_account_info(self, account_id: str) -> dict:
        row = self.connection.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown account: {account_id}")
        return dict(row)

    def get_balance(self, account_id: str) -> dict:
        # Only transactions visible on the bank clock affect the balance.
        account = self.get_account_info(account_id)
        total = self.connection.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) FROM transactions WHERE account_id = ? AND posted_at <= ?",
            (account_id, self.current_date().isoformat()),
        ).fetchone()[0]
        savings = self._savings_total(account_id)
        return {"account_id": account_id, "balance_cents": account["opening_balance_cents"] + total - savings,
                "currency": account["currency"]}

    def _savings_total(self, account_id: str) -> int:
        return self.connection.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) FROM savings_transfers WHERE account_id=? AND posted_at<=?",
            (account_id, self.current_date().isoformat()),
        ).fetchone()[0]

    def get_savings(self, account_id: str) -> dict:
        account = self.get_account_info(account_id)
        rows = self.connection.execute(
            "SELECT transfer_id, account_id, posted_at, amount_cents FROM savings_transfers "
            "WHERE account_id=? AND posted_at<=? ORDER BY posted_at, rowid",
            (account_id, self.current_date().isoformat()),
        ).fetchall()
        return {"account_id": account_id, "balance_cents": self._savings_total(account_id),
                "currency": account['currency'], "transfers": [dict(row) for row in rows]}

    def transfer_savings(self, account_id: str, transfer_id: str, direction: str, amount_cents: int) -> dict:
        """Move money atomically; positive stored amounts are deposits into savings."""
        if not isinstance(transfer_id, str) or not transfer_id.strip():
            raise ValueError('A non-empty transfer ID is required')
        if type(amount_cents) is not int or amount_cents <= 0:
            raise ValueError('Amount must be a positive integer in cents')
        if direction not in ('to_savings', 'from_savings'):
            raise ValueError('Invalid transfer direction')
        signed = amount_cents if direction == 'to_savings' else -amount_cents
        try:
            self.connection.execute('BEGIN IMMEDIATE')
            self.get_account_info(account_id)
            # The same transfer ID can be retried without moving money twice.
            existing = self.connection.execute(
                'SELECT account_id, amount_cents FROM savings_transfers WHERE transfer_id=?', (transfer_id,)
            ).fetchone()
            if existing:
                if existing['account_id'] != account_id or existing['amount_cents'] != signed:
                    raise ValueError('Transfer ID collision with different data')
                duplicate = True
            else:
                available = self.get_balance(account_id)['balance_cents'] if signed > 0 else self._savings_total(account_id)
                if amount_cents > available:
                    raise ValueError('Insufficient funds')
                self.connection.execute('INSERT INTO savings_transfers VALUES (?,?,?,?)',
                                        (transfer_id, account_id, self.current_date().isoformat(), signed))
                duplicate = False
            result = {'transfer_id': transfer_id, 'duplicate': duplicate,
                      'account_balance_cents': self.get_balance(account_id)['balance_cents'],
                      'savings_balance_cents': self._savings_total(account_id)}
            self.connection.commit()
            return result
        except Exception:
            self.connection.rollback()
            raise

    def get_transactions(self, account_id: str, start_date: str, end_date: str, category: str | None = None):
        self.get_account_info(account_id)
        try:
            start = date.fromisoformat(start_date)
            end = date.fromisoformat(end_date)
            if start.isoformat() != start_date or end.isoformat() != end_date or start >= end:
                raise ValueError
        except (ValueError, TypeError) as exc:
            raise ValueError("Dates must be YYYY-MM-DD and start_date must be before end_date") from exc

        if category is not None:
            categories = load_categories()
            if category not in {item["category"] for item in categories}:
                raise ValueError(f"Unknown category: {category}")

        visible_end = min(end, self.current_date() + timedelta(days=1))
        sql = "SELECT * FROM transactions WHERE account_id = ? AND posted_at >= ? AND posted_at < ?"
        params = [account_id, start.isoformat(), visible_end.isoformat()]
        if category is not None:
            sql += " AND category = ?"
            params.append(category)

        sql += " ORDER BY posted_at, transaction_id"
        return [dict(row) for row in self.connection.execute(sql, params)]
