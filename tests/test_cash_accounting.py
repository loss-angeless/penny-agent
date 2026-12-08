from penny.storage.db import PennyDB
from penny.finance.calculations import compute_expense_report
from penny.core.services import PennyService


def test_withdrawal_and_cash_expense_have_separate_accounting():
    db = PennyDB()
    db.initialize()
    profile = {'profile': {'profile_id': 'A', 'name': 'A', 'employment_type': 'employee', 'expected_monthly_income_cents': 100000}}
    account = {'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 100000, 'currency': 'EUR'}
    db.create_profile(profile, account)
    common = {'account_id': 'A', 'posted_at': '2026-12-01', 'currency': 'EUR', 'merchant': None, 'external_id': None}
    withdrawal = {**common, 'transaction_id': 'w', 'amount_cents': -20000, 'description': 'ATM', 'category': None, 'kind': 'withdrawal', 'source': 'mock_bank'}
    cash = {**common, 'transaction_id': 'c', 'amount_cents': -3000, 'description': 'Food', 'category': 'groceries', 'kind': 'expense', 'source': 'csv'}
    assert db.import_transactions('A', [withdrawal], 'mock_bank')['imported'] == 1
    assert db.import_transactions('A', [cash], 'csv')['imported'] == 1
    assert db.import_transactions('A', [cash], 'csv')['skipped_duplicates'] == 1
    assert db.get_balance('A')['balance_cents'] == 80000
    report = compute_expense_report(db.get_transactions('A', '2026-12-01', '2026-12-02'), '2026-12-01', '2026-12-02')
    assert report['withdrawals_cents'] == 20000
    assert report['spent_cents'] == 3000
    assert report['spent_by_category'] == {'groceries': 3000}
    db.close()


def test_cash_upload_rejects_income(tmp_path):
    db = PennyDB()
    db.initialize()
    db.create_profile({'profile': {'profile_id': 'A', 'name': 'A', 'employment_type': 'employee', 'expected_monthly_income_cents': 100000}},
                      {'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 100000, 'currency': 'EUR'})
    path = tmp_path / 'cash.json'
    path.write_text('[{"kind":"income"}]', encoding='utf-8')
    assert PennyService(db, 'A').handle_file(path)['type'] == 'import_error'
    assert db.get_balance('A')['balance_cents'] == 100000
    db.close()


def test_invalid_cash_upload_is_reported_without_changes(tmp_path):
    db = PennyDB()
    db.initialize()
    db.create_profile({'profile': {'profile_id': 'A', 'name': 'A', 'employment_type': 'employee', 'expected_monthly_income_cents': 100000}},
                      {'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 100000, 'currency': 'EUR'})
    for contents in ('not json', '["not a transaction"]'):
        path = tmp_path / 'cash.json'
        path.write_text(contents, encoding='utf-8')
        assert PennyService(db, 'A').handle_file(path)['type'] == 'import_error'
        assert db.get_balance('A')['balance_cents'] == 100000
    db.close()
