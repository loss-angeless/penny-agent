"""Run from the root of the Penny shared package: python shared/check_examples.py."""
from __future__ import annotations

import csv
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from penny.core.contracts import validate_budget, validate_document, validate_transaction


with (ROOT / 'shared/sample_transactions.csv').open(newline='', encoding='utf-8') as f:
    csv_rows = list(csv.DictReader(f))
for row in csv_rows:
    row['amount_cents'] = int(row['amount_cents'])
    row['merchant'] = row['merchant'] or None
    row['external_id'] = row['external_id'] or None
with (ROOT / 'shared/sample_transactions.json').open(encoding='utf-8') as f:
    json_rows = json.load(f)
assert csv_rows == json_rows, 'The CSV and JSON fixtures are not the same dataset'
for row in csv_rows:
    validate_transaction(row)

profile_data = json.loads((ROOT / 'shared/sample_profile.json').read_text(encoding='utf-8'))
for budget in profile_data['budgets']:
    validate_budget(budget)
doc = json.loads((ROOT / 'shared/sample_document.json').read_text(encoding='utf-8'))
validate_document(doc)

connection = sqlite3.connect(':memory:')
connection.executescript((ROOT / 'shared/schema.sql').read_text(encoding='utf-8'))
connection.execute('INSERT INTO profiles (profile_id,name,employment_type,expected_monthly_income_cents) VALUES (?,?,?,?)', tuple(profile_data['profile'].values()))
connection.execute('INSERT INTO accounts (account_id,profile_id,opening_balance_cents,currency) VALUES (?,?,?,?)', tuple(profile_data['account'].values()))
for c in json.loads((ROOT / 'shared/categories.json').read_text(encoding='utf-8')):
    connection.execute('INSERT INTO categories (category,label,type) VALUES (?,?,?)', (c['category'],c['label'],c['type']))
for row in json_rows:
    connection.execute(
        'INSERT INTO transactions (transaction_id,account_id,posted_at,amount_cents,currency,description,merchant,category,kind,source,external_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
        tuple(row.values())
    )
for b in profile_data['budgets']:
    connection.execute('INSERT INTO budgets (budget_id,profile_id,month,category,limit_cents) VALUES (?,?,?,?,?)', tuple(b.values()))
assert connection.execute('PRAGMA foreign_key_check').fetchall() == []
result = connection.execute('SELECT opening_balance_cents FROM accounts WHERE account_id=?', ('A',)).fetchone()[0]
result += connection.execute('SELECT COALESCE(SUM(amount_cents),0) FROM transactions WHERE account_id=?', ('A',)).fetchone()[0]
assert result == profile_data['fixture_expected_balance_cents'], (result, profile_data['fixture_expected_balance_cents'])
connection.close()
print(f'OK: {len(json_rows)} transactions, categories, schema, budget, document, balance={result/100:.2f} EUR')
