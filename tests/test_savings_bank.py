"""Savings transfers use the real local MCP server and do not become expenses."""
import asyncio
from datetime import date
import json
from pathlib import Path

import pytest

from penny.bank.client import call_bank, connect_bank
from penny.bank.ingestion import read_transactions
from penny.bank.sync import sync_transactions
from penny.finance.calculations import compute_expense_report
from penny.storage.db import PennyDB
from revoloot.bootstrap import create_bank
from revoloot.store import MockBankStore


ROOT = Path(__file__).resolve().parents[1]


def test_savings_mcp_sync_and_accounting(tmp_path):
    profile_file = ROOT / 'simulation/datasets/profiles/profile_A_config.json'
    history_file = ROOT / 'simulation/datasets/profiles/profile_A.json'
    profile = json.loads(profile_file.read_text(encoding='utf-8'))
    rows, _ = read_transactions(history_file)
    bank_path = tmp_path / 'bank.db'
    create_bank(bank_path, profile_file, history_file, date(2026, 12, 1))
    db = PennyDB(tmp_path / 'penny.db')
    db.initialize()
    db.create_profile(profile, profile['account'])
    db.import_transactions('A', rows, 'mock_bank')

    async def exercise():
        async with connect_bank(bank_path) as session:
            savings = await call_bank(session, 'get_savings', {'account_id': 'A'})
            assert savings['balance_cents'] == 0 and savings['transfers'] == []
            initial = db.get_balance('A')['balance_cents']
            before = compute_expense_report(db.get_transactions('A', '2025-12-01', '2026-12-02'), '2025-12-01', '2026-12-02')
            deposit = {'account_id': 'A', 'transfer_id': 'deposit-1', 'direction': 'to_savings', 'amount_cents': 10000}
            receipt = await call_bank(session, 'transfer_savings', deposit)
            assert receipt['savings_balance_cents'] == 10000
            assert receipt['account_balance_cents'] == initial - 10000
            assert (await call_bank(session, 'transfer_savings', deposit))['duplicate'] is True
            with pytest.raises(RuntimeError):
                await call_bank(session, 'transfer_savings', {**deposit, 'amount_cents': 5000})
            for value in (0, -1):
                with pytest.raises(RuntimeError):
                    await call_bank(session, 'transfer_savings', {**deposit, 'transfer_id': 'invalid', 'amount_cents': value})
            with pytest.raises(RuntimeError):
                await call_bank(session, 'transfer_savings', {**deposit, 'transfer_id': 'large', 'amount_cents': initial + 1})
            await sync_transactions(session, db, 'A', date(2026, 11, 30))
            assert db.get_balance('A')['balance_cents'] == initial
            await sync_transactions(session, db, 'A', date(2026, 12, 1))
            await sync_transactions(session, db, 'A', date(2026, 12, 1))
            assert db.get_balance('A')['balance_cents'] == initial - 10000
            assert compute_expense_report(db.get_transactions('A', '2025-12-01', '2026-12-02'), '2025-12-01', '2026-12-02') == before
            with pytest.raises(RuntimeError):
                await call_bank(session, 'transfer_savings', {**deposit, 'transfer_id': 'too-much', 'direction': 'from_savings', 'amount_cents': 10001})
            result = await call_bank(session, 'transfer_savings', {**deposit, 'transfer_id': 'return-1', 'direction': 'from_savings', 'amount_cents': 4000})
            assert result['savings_balance_cents'] == 6000
            await sync_transactions(session, db, 'A', date(2026, 12, 1))
            assert db.get_balance('A')['balance_cents'] == initial - 6000

    try:
        asyncio.run(exercise())
    finally:
        db.close()
    bank = MockBankStore(bank_path)
    try:
        assert bank.get_savings('A')['balance_cents'] == 6000
        assert len(bank.get_savings('A')['transfers']) == 2
    finally:
        bank.close()
    db = PennyDB(tmp_path / 'penny.db')
    try:
        assert db.get_balance('A')['balance_cents'] == 1293497 - 6000
    finally:
        db.close()


def test_concurrent_transfers_cannot_overspend(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    profile_file = ROOT / 'simulation/datasets/profiles/profile_A_config.json'
    history_file = ROOT / 'simulation/datasets/profiles/profile_A.json'
    path = tmp_path / 'bank.db'
    create_bank(path, profile_file, history_file, date(2026, 12, 1))

    def deposit(transfer_id):
        bank = MockBankStore(path)
        try:
            return bank.transfer_savings('A', transfer_id, 'to_savings', 800000)
        except ValueError:
            return None
        finally:
            bank.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(deposit, ['first', 'second']))
    assert sum(result is not None for result in results) == 1
    bank = MockBankStore(path)
    try:
        assert bank.get_savings('A')['balance_cents'] == 800000
    finally:
        bank.close()
def test_legacy_bank_database_adds_savings_table(tmp_path):
    import sqlite3
    path = tmp_path / 'legacy.db'
    con = sqlite3.connect(path)
    con.executescript("""CREATE TABLE accounts (account_id TEXT PRIMARY KEY, profile_id TEXT,
        opening_balance_cents INTEGER, currency TEXT);
        CREATE TABLE clock (id INTEGER PRIMARY KEY, current_date TEXT);
        INSERT INTO accounts VALUES ('A','A',10000,'EUR');
        INSERT INTO clock VALUES (1,'2026-12-01');""")
    con.close()
    bank = MockBankStore(path)
    try:
        assert bank.get_savings('A')['balance_cents'] == 0
    finally:
        bank.close()


def test_legacy_penny_database_keeps_balance(tmp_path):
    path = tmp_path / 'penny.db'
    db = PennyDB(path)
    db.initialize()
    db.create_profile({'profile': {'profile_id': 'A', 'name': 'A', 'employment_type': 'employee',
                                   'expected_monthly_income_cents': None}},
                      {'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 12345, 'currency': 'EUR'})
    db.connection.execute('DROP TABLE savings_transfers')
    db.connection.commit()
    db.close()
    db = PennyDB(path)
    try:
        assert db.get_balance('A')['balance_cents'] == 12345
        assert db.connection.execute('SELECT COUNT(*) FROM savings_transfers').fetchone()[0] == 0
    finally:
        db.close()
