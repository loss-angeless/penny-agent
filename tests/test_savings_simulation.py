"""Independent savings checks must detect missing, altered and duplicate actions."""
import sqlite3

from simulation.evaluation.check_run import check_savings


def test_savings_check_detects_missing_action_and_unexpected_transfer(tmp_path):
    for name in ('bank.db', 'state.db'):
        with sqlite3.connect(tmp_path / name) as con:
            con.execute('CREATE TABLE savings_transfers (transfer_id TEXT, account_id TEXT, posted_at TEXT, amount_cents INTEGER)')
    action = {'day': 2, 'balance_cents': 1000, 'transfer_count': 1,
              'account_balance_cents': 9000, 'response_contains': 'Transfer completed.'}
    truth = {'timeline': {'savings_actions': [action]}}
    assert check_savings(tmp_path, [], truth, 2)['status'] == 'FAIL'
    expected = {key: action[key] for key in ('balance_cents', 'transfer_count', 'account_balance_cents', 'response_contains')}
    events = [{'day': 2, 'expected_savings': expected, 'savings_passed': True}]
    for name in ('bank.db', 'state.db'):
        with sqlite3.connect(tmp_path / name) as con:
            con.execute("INSERT INTO savings_transfers VALUES ('id','A','2026-12-02',1000)")
    assert check_savings(tmp_path, events, truth, 2)['status'] == 'PASS'
    with sqlite3.connect(tmp_path / 'bank.db') as con:
        con.execute("INSERT INTO savings_transfers VALUES ('extra','A','2026-12-02',1000)")
    assert check_savings(tmp_path, events, truth, 2)['status'] == 'FAIL'
    events[0]['expected_savings']['balance_cents'] = 1
    assert check_savings(tmp_path, events, truth, 2)['status'] == 'FAIL'
