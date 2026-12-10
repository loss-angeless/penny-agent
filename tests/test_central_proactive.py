from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from penny.proactive.memory import Autonomy, wake_times
from penny.proactive.scheduler import CentralProactive
from penny.storage.db import PennyDB


def finish(coro):
    with pytest.raises(StopIteration) as stopped:
        coro.send(None)
    return stopped.value.value


def make_db():
    db = PennyDB()
    db.initialize()
    db.create_profile({'profile': {'profile_id': 'A', 'name': 'A', 'employment_type': 'employee', 'expected_monthly_income_cents': 100000}},
                      {'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 100000, 'currency': 'EUR'})
    return db


class Silent:
    async def choose(self, candidates, day, stale, last_sync):
        return {'status': 'skipped'}


def test_schedule_spreads_wakes():
    assert [t.strftime('%H:%M') for t in wake_times(3)] == ['09:00', '15:00', '21:00']
    assert [t.strftime('%H:%M') for t in wake_times(1)] == ['15:00']
    with pytest.raises(ValueError):
        wake_times(6)


def test_due_reminder_survives_silence_pause_and_restart(tmp_path):
    db = make_db()
    engine = CentralProactive(db, 'A', tmp_path / 'unused.db', Silent(), providers=[])
    store = Autonomy(db, 'A')
    reminder = store.add_reminder('Pay the utility bill', '2026-12-10')
    now = datetime(2026, 12, 10, 9, tzinfo=ZoneInfo('Europe/Rome'))
    store.update(enabled=0)
    assert finish(engine.wake(now))['status'] == 'paused'
    assert store.reminders()[0]['reminder_id'] == reminder['id']
    store.update(enabled=1)
    assert finish(engine.wake(now))['outbox_id']
    assert finish(engine.wake(now))['outbox_id'] is None
    messages = []
    async def send(text):
        messages.append(text)
    resumed = CentralProactive(db, 'A', tmp_path / 'unused.db', Silent(), providers=[])
    assert finish(resumed.deliver(now, send))[0]['status'] == 'sent'
    assert len(messages) == 1 and 'Pay the utility bill' in messages[0]
    assert not store.reminders()
    assert not finish(resumed.deliver(now, send))
    db.close()


@pytest.mark.parametrize('model_failure', [False, True])
def test_periodic_report_survives_model_silence(tmp_path, model_failure):
    class Decider:
        async def choose(self, candidates, day, stale, last_sync):
            if model_failure:
                raise RuntimeError('Model unavailable')

            return {'status': 'skipped'}

    db = make_db()

    engine = CentralProactive(
        db, 'A', tmp_path / 'unused.db',
        Decider(), providers=[]
    )

    event = {
        'source': 'finance',
        'feature': 'report',
        'event_id': 'A:report:2026-11-23:2026-11-30',
        'facts': {
            'type': 'periodic_report',
            'frequency_days': 7,
            'period_start': '2026-11-23',
            'period_end_inclusive': '2026-11-29',
            'income_display': '0.00 EUR',
            'spent_display': '186.61 EUR',
            'withdrawals_display': '0.00 EUR',
            'net_display': '-186.61 EUR',
            'category_totals_display': {
                'groceries': '58.61 EUR',
                'leisure': '37.50 EUR',
                'other': '90.50 EUR'
            }
        }
    }

    optional = {
        'source': 'observation',
        'event_id': 'optional',
        'facts': {'value': 1}
    }

    now = datetime(
        2026, 12, 1, 9,
        tzinfo=ZoneInfo('Europe/Rome')
    )

    result = finish(engine.wake(
        now, manual_candidates=[event, optional]
    ))

    assert result['outbox_id']
    assert result['selected_ids'] == [
        'finance:A:report:2026-11-23:2026-11-30'
    ]

    messages = []

    async def send(text):
        messages.append(text)

    delivery = finish(engine.deliver(now, send))

    assert delivery[0]['status'] == 'sent'
    assert len(messages) == 1
    assert '2026-11-23' in messages[0]
    assert '2026-11-29' in messages[0]
    assert '186.61 EUR' in messages[0]
    assert 'groceries: 58.61 EUR' in messages[0]
    assert 'leisure: 37.50 EUR' in messages[0]

    repeated = finish(engine.wake(
        now + timedelta(days=1),
        manual_candidates=[event, optional]
    ))

    assert repeated['outbox_id'] is None

    db.close()

def test_multiple_candidates_are_combined_and_deduplicated(tmp_path):
    class SelectBoth:
        async def choose(self, candidates, day, stale, last_sync):
            return {'status': 'ready', 'event_ids': [item['event_id'] for item in candidates], 'message': 'Two updates.'}
    db = make_db()
    engine = CentralProactive(db, 'A', tmp_path / 'unused.db', SelectBoth(), providers=[])
    events = [{'source': 'finance', 'event_id': str(i), 'facts': {'value': i}} for i in range(2)]
    now = datetime(2026, 12, 10, 9, tzinfo=ZoneInfo('Europe/Rome'))
    result = finish(engine.wake(now, manual_candidates=events))
    assert result['selected_ids'] == ['finance:0', 'finance:1']
    delivered = []
    async def send(text): delivered.append(text)
    finish(engine.deliver(now, send))
    assert delivered == ['Two updates.']
    assert not finish(engine.wake(now, manual_candidates=events))['candidate_ids']
    db.close()


def test_delivery_retries_pause_and_uncertain_failure(tmp_path):
    db = make_db()
    engine = CentralProactive(db, 'A', tmp_path / 'unused.db', Silent(), providers=[])
    reminder = engine.store.add_reminder('Pay the utility bill', '2026-12-10')
    now = datetime(2026, 12, 10, 9, tzinfo=ZoneInfo('Europe/Rome'))
    finish(engine.wake(now))
    attempts = []
    async def failing_send(text):
        attempts.append(text)
        raise TimeoutError('uncertain delivery')
    assert finish(engine.deliver(now, failing_send))[0]['status'] == 'retry'
    assert finish(engine.deliver(now + timedelta(seconds=29), failing_send)) == []
    engine.store.update(enabled=0)
    assert finish(engine.deliver(now + timedelta(seconds=31), failing_send)) == []
    engine.store.update(enabled=1)
    assert finish(engine.deliver(now + timedelta(seconds=31), failing_send))[0]['status'] == 'retry'
    assert finish(engine.deliver(now + timedelta(seconds=62), failing_send))[0]['status'] == 'uncertain'
    assert len(attempts) == 3
    assert finish(engine.deliver(now + timedelta(minutes=5), failing_send)) == []
    assert engine.store.reminders()[0]['reminder_id'] == reminder['id']
    assert finish(engine.wake(now + timedelta(minutes=5)))['outbox_id'] is None
    db.close()


def test_inflight_last_attempt_becomes_uncertain_after_lease(tmp_path):
    db = make_db()
    engine = CentralProactive(db, 'A', tmp_path / 'unused.db', Silent(), providers=[])
    engine.store.add_reminder('Pay the utility bill', '2026-12-10')
    now = datetime(2026, 12, 10, 9, tzinfo=ZoneInfo('Europe/Rome'))
    ident = finish(engine.wake(now))['outbox_id']
    with db.connection:
        db.connection.execute("UPDATE central_outbox SET status='in_flight', attempts=3, next_attempt_at=? WHERE id=?",
                              (now.astimezone(timezone.utc).isoformat(), ident))
    async def never_send(_):
        raise AssertionError('The exhausted attempt must not be sent again')
    assert finish(engine.deliver(now, never_send)) == []
    assert db.connection.execute('SELECT status, possibly_sent FROM central_outbox WHERE id=?', (ident,)).fetchone()[:] == ('uncertain', 1)
    db.close()


def test_cancelled_reminder_is_not_sent_from_pending_outbox(tmp_path):
    db = make_db()
    engine = CentralProactive(db, 'A', tmp_path / 'unused.db', Silent(), providers=[])
    reminder = engine.store.add_reminder('Pay the utility bill', '2026-12-10')
    now = datetime(2026, 12, 10, 9, tzinfo=ZoneInfo('Europe/Rome'))
    outbox_id = finish(engine.wake(now))['outbox_id']
    assert engine.store.cancel_reminder(reminder['id'])
    messages = []
    async def send(text): messages.append(text)
    finish(engine.deliver(now, send))
    assert messages == []
    assert db.connection.execute('SELECT status FROM central_outbox WHERE id=?', (outbox_id,)).fetchone()[0] == 'cancelled'
    db.close()


def test_cancelled_reminder_does_not_remove_other_outbox_content(tmp_path):
    class Select:
        async def choose(self, candidates, day, stale, last_sync):
            return {'status': 'ready', 'event_id': candidates[0]['event_id'], 'message': 'Budget update.'}
    db = make_db()
    engine = CentralProactive(db, 'A', tmp_path / 'unused.db', Select(), providers=[])
    reminder = engine.store.add_reminder('Pay the utility bill', '2026-12-10')
    now = datetime(2026, 12, 10, 9, tzinfo=ZoneInfo('Europe/Rome'))
    event = {'source': 'finance', 'event_id': 'budget', 'facts': {'category': 'groceries'}}
    finish(engine.wake(now, manual_candidates=[event]))
    assert engine.store.cancel_reminder(reminder['id'])
    messages = []
    async def send(text): messages.append(text)
    assert finish(engine.deliver(now, send))[0]['status'] == 'sent'
    assert messages == ['Budget update.']
    assert engine.known('finance:budget')
    db.close()


def test_rescheduled_reminder_is_available_again_when_due(tmp_path):
    db = make_db()
    engine = CentralProactive(db, 'A', tmp_path / 'unused.db', Silent(), providers=[])
    reminder = engine.store.add_reminder('Pay the utility bill', '2026-12-10')
    now = datetime(2026, 12, 10, 9, tzinfo=ZoneInfo('Europe/Rome'))
    finish(engine.wake(now))
    with db.connection:
        db.connection.execute("UPDATE autonomy_reminders SET due_at='2026-12-11T00:00:00' WHERE reminder_id=?", (reminder['id'],))
    async def never_send(_): raise AssertionError('The reminder is not due yet')
    assert finish(engine.deliver(now, never_send))[0]['status'] == 'cancelled'
    assert finish(engine.wake(now + timedelta(days=1)))['outbox_id']
    db.close()


def test_telegram_handler_proactivity_menu_and_unknown_command(tmp_path):
    import json
    from types import SimpleNamespace
    from penny.core.session import TelegramSession
    from penny.telegram_bot.bot import TelegramHandlers

    session = TelegramSession.open(tmp_path, None, 'A')
    db = PennyDB(session.database)
    db.create_profile({'profile': {'profile_id': 'A', 'name': 'A', 'employment_type': 'employee', 'expected_monthly_income_cents': 100000}},
                      {'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 100000, 'currency': 'EUR'})
    db.close()
    (session.path / 'wizard.json').write_text(json.dumps({'step': 'done', 'source': 'revoloot'}), encoding='utf-8')
    replies = []
    async def reply(text):
        replies.append(text)
    message = SimpleNamespace(text='/proactive', reply_text=reply)
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=42, type='private'), effective_message=message)
    handler = TelegramHandlers(session, 'A', '42', {})
    finish(handler.message(update, None))
    assert '3 wakes/day' in replies[-1]
    message.text = 'wakes'
    finish(handler.message(update, None))
    message.text = '5'
    finish(handler.message(update, None))
    assert '5 per day' in replies[-1]
    message.text = '/income'
    finish(handler.message(update, None))
    message.text = '1200'
    finish(handler.message(update, None))
    assert 'income updated' in replies[-1]
    for command in ('/checkin', '/saldo', '/reddito', '/proattivita', '/unknown'):
        message.text = command
        finish(handler.message(update, None))
        assert 'not recognized' in replies[-1] and '/proactive' in replies[-1]


def test_help_explains_commands_during_setup_and_simulation(tmp_path):
    from types import SimpleNamespace
    from penny.core.preferences import COMMANDS
    from penny.core.services import PennyService
    from penny.core.session import TelegramSession
    from penny.telegram_bot.bot import TelegramHandlers
    session = TelegramSession.open(tmp_path, None, 'A')
    replies = []
    async def reply(text):
        replies.append(text)
    message = SimpleNamespace(text='/help', reply_text=reply)
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=42, type='private'), effective_message=message)
    handler = TelegramHandlers(session, 'A', '42', {})
    finish(handler.message(update, None))
    assert all(command in replies[-1] for command in COMMANDS)
    assert not (session.path / 'wizard.json').exists()
    message.text = '/saldo'
    finish(handler.message(update, None))
    assert 'not recognized' in replies[-1] and '/balance' in replies[-1]
    db = PennyDB(session.database)
    try:
        response = PennyService(db, 'A').handle_message('/help')
        assert all(command in response['text'] for command in COMMANDS)
    finally:
        db.close()


def test_bank_sync_uses_previous_day_and_recovers(tmp_path, monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from penny.proactive.scheduler import CentralScheduler
    from revoloot.store import MockBankStore
    db = make_db()
    bank = MockBankStore(tmp_path / 'bank.db')
    bank.initialize({'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 100000, 'currency': 'EUR'}, datetime(2026, 12, 1).date())
    bank.close()
    calls = []
    @asynccontextmanager
    async def connect(path):
        yield object()
    async def sync(session, database, account_id, cutoff):
        calls.append(cutoff.isoformat())
        if len(calls) == 1:
            raise RuntimeError('bank offline')
        return {'errors': []}
    monkeypatch.setattr('penny.bank.client.connect_bank', connect)
    monkeypatch.setattr('penny.bank.sync.sync_transactions', sync)
    scheduler = CentralScheduler(SimpleNamespace(path=tmp_path), 'A', {'model': {}}, None, '42', decider=Silent())
    now = datetime(2026, 12, 5, 1, tzinfo=ZoneInfo('Europe/Rome'))
    assert finish(scheduler.sync(db, now)) == (True, None)
    assert finish(scheduler.sync(db, now)) == (False, '2026-12-04')
    assert calls == ['2026-12-04', '2026-12-04']
    assert Autonomy(db, 'A').state()['last_sync_day'] == '2026-12-04'
    db.close()

@pytest.mark.parametrize('model_failure', [False, True])
def test_budget_alert_survives_model_silence(tmp_path, model_failure):
    class Decider:
        async def choose(self, candidates, day, stale, last_sync):
            if model_failure:
                raise RuntimeError('Model unavailable')

            return {'status': 'skipped'}

    db = make_db()

    engine = CentralProactive(
        db, 'A', tmp_path / 'unused.db',
        Decider(), providers=[]
    )

    event = {
        'source': 'finance',
        'feature': 'budget',
        'event_id': 'A:2026-12:shopping:80',
        'facts': {
            'type': 'budget_alert',
            'category': 'shopping',
            'month': '2026-12',
            'threshold_pct': 80,
            'spent_display': '85.00 EUR',
            'limit_display': '100.00 EUR',
            'remaining_display': '15.00 EUR'
        }
    }

    optional = {
        'source': 'observation',
        'event_id': 'optional',
        'facts': {'value': 1}
    }

    now = datetime(
        2026, 12, 20, 9,
        tzinfo=ZoneInfo('Europe/Rome')
    )

    result = finish(engine.wake(
        now, manual_candidates=[event, optional]
    ))

    assert result['outbox_id']
    assert result['selected_ids'] == [
        'finance:A:2026-12:shopping:80'
    ]

    messages = []

    async def send(text):
        messages.append(text)

    delivery = finish(engine.deliver(now, send))

    assert delivery[0]['status'] == 'sent'
    assert len(messages) == 1
    assert 'shopping' in messages[0]
    assert '80%' in messages[0]
    assert '85.00 EUR' in messages[0]
    assert '100.00 EUR' in messages[0]
    assert '15.00 EUR' in messages[0]

    repeated = finish(engine.wake(
        now + timedelta(days=1),
        manual_candidates=[event, optional]
    ))

    assert repeated['outbox_id'] is None

    db.close()

def test_document_deadline_deduplication_across_days(tmp_path):
    class Select:
        async def choose(self, candidates, day, stale, last_sync):
            return {
                'status': 'ready',
                'event_id': candidates[0]['event_id'],
                'message': 'Gas bill deadline.'
            }

    db = make_db()

    engine = CentralProactive(
        db, 'A', tmp_path / 'unused.db',
        Select(), providers=[]
    )

    event = {
        'source': 'documents',
        'feature': 'documents',
        'event_id': 'deadline:gas:2026-12-19',
        'facts': {
            'document_id': 'gas',
            'due_date': '2026-12-19',
            'amount_display': '147.75 EUR',
            'days_until_due': 7
        }
    }

    now = datetime(
        2026, 12, 12, 9,
        tzinfo=ZoneInfo('Europe/Rome')
    )

    result = finish(engine.wake(
        now, manual_candidates=[event]
    ))

    assert result['outbox_id']
    assert result['selected_ids'] == [
        'documents:deadline:gas:2026-12-19'
    ]

    messages = []

    async def send(text):
        messages.append(text)

    assert finish(engine.deliver(now, send))[0]['status'] == 'sent'

    # Restart the scheduler and check the following six days.
    engine = CentralProactive(
        db, 'A', tmp_path / 'unused.db',
        Select(), providers=[]
    )

    for day in range(1, 7):
        event['facts']['days_until_due'] = 7 - day

        repeated = finish(engine.wake(
            now + timedelta(days=day),
            manual_candidates=[event]
        ))

        assert repeated['outbox_id'] is None

    assert len(messages) == 1

    # A different bill deadline must remain eligible.
    event['event_id'] = 'deadline:gas:2026-12-20'
    event['facts']['due_date'] = '2026-12-20'

    result = finish(engine.wake(
        now + timedelta(days=6),
        manual_candidates=[event]
    ))

    assert result['outbox_id']

    db.close()