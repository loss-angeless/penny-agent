import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from penny.proactive.commitments.store import Commitments
from penny.proactive.commitments.dialog import CommitmentDialog
from penny.proactive.cycle.scheduler import CentralProactive
from penny.storage.db import PennyDB


def db_for_test():
    db = PennyDB()
    db.initialize()
    db.create_profile({'profile': {'profile_id': 'A', 'name': 'A', 'employment_type': 'employee', 'expected_monthly_income_cents': 100000}},
                      {'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 100000, 'currency': 'EUR'})
    return db


class Model:
    async def ainvoke(self, messages):
        if 'Classify this input' in messages[0].content:
            return SimpleNamespace(content=json.dumps({'decision': 'allow', 'reason': 'finance', 'intent': 'action'}))
        return SimpleNamespace(content=json.dumps({'kind': 'report', 'description': '', 'due_at': '2026-12-01T09:00:00',
            'interval_days': 3, 'report_days': 3, 'category': '', 'threshold_pct': 0}))


def test_dialog_requires_confirmation_and_cancellation():
    db = db_for_test()
    dialog = CommitmentDialog(db, 'A', Model())
    async def check():
        assert 'confirm or cancel' in await dialog.handle('Send a report every three days', datetime(2026, 12, 1).date())
        assert dialog.store.list() == []
        assert 'confirmed' in await dialog.handle('confirm', datetime(2026, 12, 1).date())
        ident = dialog.store.list()[0]['id']
        assert 'confirm' in await dialog.handle('/commitments cancel ' + ident, datetime(2026, 12, 1).date())
        assert dialog.store.list()
        assert 'cancelled' in await dialog.handle('confirm', datetime(2026, 12, 1).date())
        assert dialog.store.list() == []
    asyncio.run(check())
    db.close()


def test_report_retry_catchup_and_uncertain_delivery(tmp_path):
    db = db_for_test()
    class Decider:
        fail = True
        async def prepare_commitment(self, item, *args):
            if self.fail: return {'status': 'error', 'reason': 'model_unavailable'}
            return {'status': 'ready', 'message': 'Verified report'}
    decider = Decider()
    engine = CentralProactive(db, 'A', tmp_path / 'unused', decider, providers=[])
    ident = engine.commitments.create({'kind': 'report', 'interval_days': 3, 'report_days': 3, 'due_at': '2026-12-01T09:00:00'})
    now = datetime(2026, 12, 8, 9, tzinfo=ZoneInfo('Europe/Rome'))
    async def check():
        first = await engine.wake(now)
        assert first['decision'] == 'error' and first['outbox_id'] is None
        assert engine.commitments.list()[0]['next_due'].startswith('2026-12-01')
        decider.fail = False
        second = await engine.wake(now)
        assert second['outbox_id'] and second['commitment'].endswith('2026-12-07T09:00:00')
        async def send(_): raise TimeoutError()
        assert (await engine.deliver(now, send))[0]['status'] == 'uncertain'
        assert (await engine.wake(now))['outbox_id'] is None
        assert engine.commitments.list()[0]['next_due'].startswith('2026-12-01')
        assert (await engine.deliver(now, send)) == []
    asyncio.run(check())
    db.close()


def test_legacy_reminder_is_not_lost_on_model_failure(tmp_path):
    db = db_for_test()
    class Unavailable:
        async def prepare_commitment(self, *args): raise ConnectionError()
    engine = CentralProactive(db, 'A', tmp_path / 'unused', Unavailable(), providers=[])
    engine.store.add_reminder('Pay bill', '2026-12-01')
    now = datetime(2026, 12, 2, 9, tzinfo=ZoneInfo('Europe/Rome'))
    result = asyncio.run(engine.wake(now))
    assert result['decision'] == 'error' and result['outbox_id'] is None
    assert engine.store.reminders()[0]['description'] == 'Pay bill'
    db.close()


def test_explicit_threshold_delivers_once_and_has_priority(tmp_path):
    db = db_for_test()
    with db.connection:
        db.connection.execute("INSERT INTO budgets VALUES ('b','A','2026-12','groceries',10000)")
    tx = {'transaction_id': 't', 'account_id': 'A', 'posted_at': '2026-12-01', 'amount_cents': -8000,
          'currency': 'EUR', 'description': 'Groceries', 'merchant': None, 'category': 'groceries',
          'kind': 'expense', 'source': 'mock_bank', 'external_id': 't'}
    db.import_transactions('A', [tx], 'mock_bank')
    class Decider:
        async def prepare_commitment(self, item, *args):
            assert item['budget']['spent_cents'] == 8000
            return {'status': 'ready', 'message': 'Verified threshold'}
        async def choose(self, *args): raise AssertionError('Optional work must wait')
    engine = CentralProactive(db, 'A', tmp_path / 'unused', Decider(), providers=[])
    engine.commitments.create({'kind': 'threshold', 'category': 'groceries', 'threshold_pct': 80})
    now = datetime(2026, 12, 2, 9, tzinfo=ZoneInfo('Europe/Rome'))
    async def check():
        wake = await engine.wake(now)
        assert wake['outbox_id'] and wake['commitment'].endswith(':2026-12')
        messages = []
        async def send(value): messages.append(value)
        assert (await engine.deliver(now, send))[0]['status'] == 'sent'
        assert messages == ['Verified threshold']
        assert (await engine.wake(now))['outbox_id'] is None
    asyncio.run(check())
    db.close()


def test_threshold_suggestion_reoffered_only_next_day_if_spending_changes(tmp_path):
    db = db_for_test()
    class Silent:
        async def choose(self, *args): return {'status': 'skipped'}
    engine = CentralProactive(db, 'A', tmp_path / 'unused', Silent(), providers=[])
    event = {'source': 'finance', 'event_id': 'A:2026-12:groceries:80', 'feature': 'budget',
             'facts': {'spent_cents': 8000}}
    now = datetime(2026, 12, 2, 9, tzinfo=ZoneInfo('Europe/Rome'))
    from datetime import timedelta
    async def check():
        assert len((await engine.wake(now, manual_candidates=[event]))['candidate_ids']) == 1
        event['facts']['spent_cents'] = 8100
        assert not (await engine.wake(now + timedelta(hours=1), manual_candidates=[event]))['candidate_ids']
        assert len((await engine.wake(now + timedelta(days=1), manual_candidates=[event]))['candidate_ids']) == 1
        assert not (await engine.wake(now + timedelta(days=2), manual_candidates=[event]))['candidate_ids']
    asyncio.run(check())
    db.close()
