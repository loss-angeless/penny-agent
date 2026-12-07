"""Tests for the daily scheduler and durable delivery; Telegram is always fake."""
import asyncio
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from langchain_core.messages import AIMessage
from telegram.error import BadRequest

from penny.core.checkin import Checkin
from penny.core.preferences import Preferences
from penny.core.db import PennyDB
from penny.core.proactive import ProactiveDecision, ProactiveScheduler, ProactiveStore, next_daily, parse_time, scheduled_at
from penny.core.session import TelegramSession
from penny.telegram_bot.bot import TelegramHandlers
from revoloot.bootstrap import create_bank

ROOT = Path(__file__).resolve().parents[1]
CONFIG = {"mode": "normal", "model": {"name": "fake", "base_url": "http://localhost"}, "proactive": {"daily_time": "09:00"}}


class Provider:
    def __init__(self, events): self.events = events; self.context = None
    async def collect(self, context): self.context = context; return self.events


class Decider:
    def __init__(self, status="ready"): self.status = status; self.calls = 0; self.seen = []
    async def choose(self, candidates, day, stale, last_sync):
        self.calls += 1
        self.seen = candidates
        if self.status != "ready": return {"status": self.status}
        return {"status":"ready", "event_id":candidates[-1]["event_id"], "message":"Synthetic notification"}


class Bot:
    def __init__(self, outcomes=()): self.outcomes = list(outcomes); self.calls = []
    async def send_message(self, chat_id, text):
        self.calls.append((chat_id, text))
        if self.outcomes:
            outcome = self.outcomes.pop(0)
            if outcome: raise outcome


class ProactiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.session = TelegramSession.open(self.root / "output", None, "A")
        profile = json.loads((ROOT / "simulation/datasets/profile_A_config.json").read_text(encoding="utf-8"))
        db = PennyDB(self.session.database)
        db.create_profile(profile, profile["account"])
        prefs = Preferences(db, 'A')
        with db.connection: prefs.set_state('budget', enabled=1, weekly_limit=1)
        db.close()
        (self.session.path / "wizard.json").write_text('{"step":"done","source":"csv"}', encoding="utf-8")
        self.now = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
        self.bot = Bot()
        self.decider = Decider()

    def scheduler(self, **kwargs):
        return ProactiveScheduler(self.session, "A", CONFIG, self.bot, "42", clock=lambda: self.now, decider=self.decider, **kwargs)

    def read_outbox(self):
        db = PennyDB(self.session.database)
        try: return [dict(row) for row in db.connection.execute("SELECT * FROM proactive_outbox")]
        finally: db.close()

    async def test_report_setup_through_telegram_handler(self):
        handler = TelegramHandlers(self.session, 'A', '42', CONFIG)
        for value in ('/report', 'configure', 'default', '2'):
            message = SimpleNamespace(text=value, reply_text=AsyncMock())
            update = SimpleNamespace(effective_chat=SimpleNamespace(id=42, type='private'), effective_message=message)
            await handler.message(update, None)
            self.assertTrue(message.reply_text.await_count)
        db = PennyDB(self.session.database)
        try:
            state = Preferences(db, 'A').state('report')
            self.assertEqual((state['enabled'], state['weekly_limit'], state['frequency_days']), (1, 2, 7))
        finally:
            db.close()

    async def test_unknown_commands_show_menu_without_changing_configuration(self):
        handler = TelegramHandlers(self.session, 'A', '42', CONFIG)
        for value in ('/checkin', '/unknown', '/unknown@penny_bot'):
            message = SimpleNamespace(text=value, reply_text=AsyncMock())
            update = SimpleNamespace(effective_chat=SimpleNamespace(id=42, type='private'), effective_message=message)
            await handler.message(update, None)
            reply = message.reply_text.await_args.args[0]
            self.assertIn('not recognized', reply)
            self.assertIn('/menu', reply)
            self.assertIn('/report', reply)
            self.assertIn('/budget', reply)

    async def test_both_categories_are_delivered_independently(self):
        db = PennyDB(self.session.database)
        try:
            prefs = Preferences(db, 'A')
            with db.connection: prefs.set_state('report', enabled=1, weekly_limit=1)
        finally:
            db.close()
        provider = Provider([
            {'source': 'finance', 'feature': 'report', 'event_id': 'report-one', 'facts': {}},
            {'source': 'finance', 'feature': 'budget', 'event_id': 'budget-one', 'facts': {}},
        ])
        scheduler = self.scheduler(providers=[provider])
        result = await scheduler.check(date(2026, 12, 1))
        self.assertEqual({key: value['status'] for key, value in result['categories'].items()},
                         {'report': 'reserved', 'budget': 'reserved', 'documents': 'disabled'})
        await scheduler.deliver_due(self.now)
        self.assertEqual(len(self.bot.calls), 2)
        self.assertEqual({row['feature'] for row in self.read_outbox()}, {'report', 'budget'})

    async def test_document_event_has_separate_limit_and_ignores_stale_bank(self):
        db = PennyDB(self.session.database)
        try:
            prefs = Preferences(db, 'A')
            with db.connection: prefs.set_state('documents', enabled=1, weekly_limit=1)
        finally:
            db.close()
        provider = Provider([{'source': 'documents', 'feature': 'documents', 'event_id': 'deadline-1', 'facts': {}}])
        scheduler = self.scheduler(providers=[provider])
        with patch.object(scheduler, 'refresh_bank', new=AsyncMock(return_value=(True, '2026-11-30'))):
            result = await scheduler.check(date(2026, 12, 1))
        self.assertEqual(result['categories']['documents']['status'], 'reserved')
        await scheduler.deliver_due(self.now)
        self.assertEqual(self.read_outbox()[0]['feature'], 'documents')
        self.assertEqual(len(self.bot.calls), 1)

    async def test_empty_registry_never_calls_model_or_bot(self):
        scheduler = self.scheduler(providers=[])
        self.assertEqual((await scheduler.check(date(2026,12,1)))['categories']['budget']['status'], "no_candidate")
        self.assertEqual((await scheduler.check(date(2026,12,1)))["status"], "already_checked")
        await scheduler.deliver_due(self.now)
        self.assertEqual(self.decider.calls, 0)
        self.assertEqual(self.bot.calls, [])

    async def test_financial_provider_reaches_delivery_and_deduplicates(self):
        transactions = json.loads((ROOT / "simulation/datasets/profile_A.json").read_text(encoding="utf-8"))
        db = PennyDB(self.session.database)
        try:
            self.assertEqual(db.import_transactions("A", transactions, "csv")["errors"], [])
            prefs = Preferences(db, 'A')
            with db.connection:
                prefs.set_state('budget', enabled=0)
                prefs.set_state('report', enabled=1, weekly_limit=1)
        finally:
            db.close()

        scheduler = self.scheduler()
        result = await scheduler.check(date(2026, 11, 30))
        self.assertEqual(result['categories']['report']['status'], "reserved")
        self.assertTrue(result['categories']['report']["event_id"].startswith("finance:"))
        await scheduler.deliver_due(self.now)
        self.assertEqual(len(self.bot.calls), 1)
        self.assertEqual(self.read_outbox()[0]["status"], "sent")

        # A restarted scheduler must not reserve the same delivered event again.
        scheduler = self.scheduler(resumed=True)
        await scheduler.check(date(2026, 12, 1))
        await scheduler.deliver_due(self.now)
        self.assertEqual(len(self.bot.calls), 1)

    async def test_multiple_candidates_choose_one_and_deliver_without_database_lock(self):
        provider = Provider([{"source":"finance","event_id":"a","facts":{}}, {"source":"finance","event_id":"b","facts":{"note":"synthetic"}}])
        async def send(chat_id, text):
            other = PennyDB(self.session.database)
            try:
                with other.connection: other.connection.execute("UPDATE proactive_preferences SET weekly_limit=1 WHERE account_id='A' AND feature='budget'")
            finally: other.close()
            self.bot.calls.append((chat_id,text))
        self.bot.send_message = send
        scheduler = self.scheduler(providers=[provider])
        result = await scheduler.check(date(2026,12,1))
        self.assertEqual(result['categories']['budget']["status"], "reserved")
        self.assertEqual(len(self.decider.seen), 2)
        await scheduler.deliver_due(self.now)
        self.assertEqual(len(self.bot.calls), 1)
        self.assertEqual(self.read_outbox()[0]["status"], "sent")
        self.assertEqual((await scheduler.check(date(2026,12,2)))['categories']['budget']["status"], "limit_reached")

    async def test_three_attempts_persist_and_uncertainty_counts(self):
        self.bot.outcomes = [TimeoutError(), TimeoutError(), TimeoutError()]
        scheduler = self.scheduler(providers=[Provider([{"source":"finance","event_id":"a","facts":{}}])])
        await scheduler.check(date(2026,12,1))
        await scheduler.deliver_due(self.now)
        self.assertEqual(self.read_outbox()[0]["status"], "retry")
        self.now += timedelta(seconds=10)
        scheduler = self.scheduler(providers=[] , resumed=True)
        await scheduler.deliver_due(self.now)
        self.now += timedelta(seconds=30)
        await scheduler.deliver_due(self.now)
        row = self.read_outbox()[0]
        self.assertEqual((row["status"],row["attempts"]), ("uncertain",3))
        await scheduler.deliver_due(self.now + timedelta(hours=1))
        self.assertEqual(len(self.bot.calls),3)
        db = PennyDB(self.session.database)
        try: self.assertFalse(ProactiveStore(db,'A').quota(date(2026,12,1)))
        finally: db.close()

    async def test_inflight_attempt_is_recovered_after_restart(self):
        db = PennyDB(self.session.database)
        store = ProactiveStore(db,'A')
        self.assertTrue(store.reserve(date(2026,12,1),'finance:crash','Synthetic notification'))
        self.assertTrue(store.attempt_started('finance:crash', self.now))
        db.close()
        self.now += timedelta(seconds=121)
        scheduler = self.scheduler(providers=[], resumed=True)
        await scheduler.deliver_due(self.now)
        row = self.read_outbox()[0]
        self.assertEqual((row['status'], row['attempts'], row['possibly_sent']), ('sent',2,1))
        self.assertEqual(len(self.bot.calls),1)

    async def test_retry_reserves_a_slot_in_the_new_week(self):
        db = PennyDB(self.session.database)
        store = ProactiveStore(db,'A')
        self.assertTrue(store.reserve(date(2026,12,6),'finance:old','old'))
        self.assertTrue(store.reserve(date(2026,12,7),'finance:new','new'))
        self.assertFalse(store.move_slot('finance:old',date(2026,12,7)))
        self.assertEqual(db.connection.execute("SELECT slot_date FROM proactive_outbox WHERE event_id='finance:old'").fetchone()[0], '2026-12-06')
        db.close()

    async def test_retry_success_and_paused_delivery(self):
        self.bot.outcomes = [TimeoutError(), None]
        scheduler = self.scheduler(providers=[Provider([{"source":"finance","event_id":"a","facts":{}}])])
        await scheduler.check(date(2026,12,1))
        await scheduler.deliver_due(self.now)
        self.now += timedelta(seconds=10)
        db = PennyDB(self.session.database)
        with db.connection: Preferences(db,'A').set_state('budget', enabled=0)
        db.close()
        await scheduler.deliver_due(self.now)
        self.assertEqual(len(self.bot.calls), 1)
        db = PennyDB(self.session.database)
        with db.connection: Preferences(db,'A').set_state('budget', enabled=1)
        db.close()
        await scheduler.deliver_due(self.now)
        self.assertEqual((self.read_outbox()[0]['status'], self.read_outbox()[0]['attempts']), ('sent', 2))
        await scheduler.deliver_due(self.now + timedelta(hours=1))
        self.assertEqual(len(self.bot.calls), 2)

    async def test_rejected_send_releases_slot_but_prior_timeout_does_not(self):
        for first, expected_status, available in ((BadRequest('rejected'), 'failed', True),
                                                   (TimeoutError(), 'uncertain', False)):
            with self.subTest(expected_status=expected_status):
                session = TelegramSession.open(self.root / f'out-{expected_status}', None, 'A')
                profile = json.loads((ROOT / 'simulation/datasets/profile_A_config.json').read_text(encoding='utf-8'))
                db = PennyDB(session.database)
                db.create_profile(profile, profile['account'])
                prefs = Preferences(db,'A')
                with db.connection: prefs.set_state('budget', enabled=1, weekly_limit=1)
                db.close()
                (session.path/'wizard.json').write_text('{"step":"done","source":"csv"}',encoding='utf-8')
                bot = Bot([first, BadRequest('rejected'), BadRequest('rejected')])
                scheduler = ProactiveScheduler(session,'A',CONFIG,bot,'42',providers=[Provider([{'source':'finance','event_id':'a','facts':{}}])],decider=Decider(),clock=lambda:self.now)
                await scheduler.check(date(2026,12,1))
                await scheduler.deliver_due(self.now)
                self.now += timedelta(seconds=10)
                await scheduler.deliver_due(self.now)
                self.now += timedelta(seconds=30)
                await scheduler.deliver_due(self.now)
                db = PennyDB(session.database)
                try:
                    store=ProactiveStore(db,'A')
                    status=db.connection.execute('SELECT status FROM proactive_outbox').fetchone()[0]
                    self.assertEqual(status, expected_status)
                    self.assertEqual(store.quota(date(2026,12,1)), available)
                finally:
                    db.close()

    async def test_model_selection_validates_id_and_stale_warning(self):
        class FakeModel:
            def __init__(self): self.responses = [
                '{"send":true,"event_id":"finance:a","message":"A check-in is available."}',
                '{"supported":true,"reason":"supported"}',
                '{"decision":"allow","reason":"safe"}']
            async def ainvoke(self, _messages): return AIMessage(content=self.responses.pop(0))
        decision = ProactiveDecision(CONFIG['model'], FakeModel())
        result = await decision.choose([{'event_id':'finance:a','source':'finance','facts':{}}], date(2026,12,1), True, '2026-11-30')
        self.assertEqual(result['status'], 'ready')
        self.assertIn('out of date', result['message'])
        self.assertIn('2026-11-30', result['message'])

        class WrongModel:
            async def ainvoke(self, _messages): return AIMessage(content='{"send":true,"event_id":"unknown","message":"hello"}')
        result = await ProactiveDecision(CONFIG['model'], WrongModel()).choose([{'event_id':'finance:a','facts':{}}], date(2026,12,1))
        self.assertEqual(result['status'], 'error')

        class UngroundedModel:
            def __init__(self): self.responses = [
                '{"send":true,"event_id":"finance:a","message":"Spend 500 EUR today."}',
                '{"supported":false,"reason":"amount was not supplied"}']
            async def ainvoke(self, _messages): return AIMessage(content=self.responses.pop(0))
        result = await ProactiveDecision(CONFIG['model'], UngroundedModel()).choose([{'event_id':'finance:a','facts':{}}], date(2026,12,1))
        self.assertEqual((result['status'], result['reason']), ('blocked', 'unsupported_facts'))

    async def test_disabled_and_stale_context(self):
        db = PennyDB(self.session.database)
        with db.connection: Preferences(db,'A').set_state('budget', enabled=0)
        db.close()
        provider = Provider([{"source":"finance","event_id":"a","facts":{}}])
        scheduler = self.scheduler(providers=[provider])
        self.assertEqual((await scheduler.check(date(2026,12,1)))["status"], "disabled")
        self.assertIsNone(provider.context)
        db = PennyDB(self.session.database)
        with db.connection: Preferences(db,'A').set_state('budget', enabled=1)
        db.close()
        with patch.object(scheduler,'refresh_bank',new=AsyncMock(return_value=(True,'2026-11-30'))):
            await scheduler.check(date(2026,12,1))
        self.assertTrue(provider.context.stale)
        self.assertEqual(provider.context.last_bank_sync,'2026-11-30')

    async def test_revoloot_sync_and_missing_bank_fallback(self):
        (self.session.path / 'wizard.json').write_text('{"step":"done","source":"revoloot"}', encoding='utf-8')
        db = PennyDB(self.session.database)
        try:
            scheduler = self.scheduler(providers=[])
            self.assertEqual(await scheduler.refresh_bank(db, date(2026,12,1)), (True, None))
            create_bank(self.session.path / 'bank.db', ROOT / 'simulation/datasets/profile_A_config.json',
                        ROOT / 'simulation/datasets/profile_A.csv', date(2026,12,1))
            self.assertEqual(await scheduler.refresh_bank(db, date(2026,12,1)), (False, '2026-12-01'))
            self.assertEqual(db.connection.execute('SELECT COUNT(*) FROM transactions').fetchone()[0], 264)
            self.assertEqual(await scheduler.refresh_bank(db, date(2026,12,1)), (False, '2026-12-01'))
            self.assertEqual(db.connection.execute('SELECT COUNT(*) FROM transactions').fetchone()[0], 264)
        finally:
            db.close()

    async def test_csv_never_connects_to_bank(self):
        scheduler = self.scheduler(providers=[])
        db = PennyDB(self.session.database)
        try:
            with patch('penny.core.proactive.synced_bank') as connect:
                self.assertEqual(await scheduler.refresh_bank(db, date(2026,12,1)), (False, None))
                connect.assert_not_called()
        finally:
            db.close()

    async def test_partial_csv_is_visible_to_provider_and_notification(self):
        (self.session.path/'wizard.json').write_text('{"step":"done","source":"csv","rejected":[{"row":2}]}', encoding='utf-8')
        provider = Provider([{'source':'finance','event_id':'a','facts':{}}])
        scheduler = self.scheduler(providers=[provider])
        await scheduler.check(date(2026,12,1))
        self.assertTrue(provider.context.history_incomplete)
        self.assertIn('history is incomplete', self.read_outbox()[0]['message'])

    async def test_startup_catchup_and_new_session(self):
        self.now = datetime(2026,12,2,7,0,tzinfo=timezone.utc)  # 08:00 Rome
        scheduler = self.scheduler(providers=[], resumed=True)
        with patch.object(scheduler, 'check', new=AsyncMock(return_value={'status':'no_candidate'})) as check, \
             patch.object(scheduler, 'deliver_due', new=AsyncMock()), \
             patch('penny.core.proactive.asyncio.sleep', side_effect=asyncio.CancelledError):
            with self.assertRaises(asyncio.CancelledError): await scheduler.run()
            check.assert_awaited_once_with(date(2026,12,2))
        scheduler = self.scheduler(providers=[], resumed=False)
        with patch.object(scheduler, 'check', new=AsyncMock()) as check, \
             patch.object(scheduler, 'deliver_due', new=AsyncMock()), \
             patch('penny.core.proactive.asyncio.sleep', side_effect=asyncio.CancelledError):
            with self.assertRaises(asyncio.CancelledError): await scheduler.run()
            check.assert_not_awaited()

    async def test_actual_catchup_runs_once_after_restart(self):
        self.now = datetime(2026,12,2,7,0,tzinfo=timezone.utc)
        db = PennyDB(self.session.database)
        ProactiveStore(db,'A').mark_checked(date(2026,11,28))
        db.close()
        scheduler = self.scheduler(providers=[], resumed=True)
        with patch('penny.core.proactive.asyncio.sleep', side_effect=asyncio.CancelledError):
            with self.assertRaises(asyncio.CancelledError): await scheduler.run()
            with self.assertRaises(asyncio.CancelledError): await scheduler.run()
        db = PennyDB(self.session.database)
        try: self.assertEqual(ProactiveStore(db,'A').last_checked(),date(2026,12,2))
        finally: db.close()
        log = (self.session.path/'proactive_events.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertEqual(len([line for line in log if json.loads(line).get('type')=='daily_check']),1)

    async def test_new_session_does_not_inherit_checkin(self):
        new_session = TelegramSession.open(self.root / 'output', None, 'A')
        db = PennyDB(new_session.database)
        try:
            self.assertFalse(Checkin(db,'A').state()['enabled'])
        finally:
            db.close()
        scheduler = ProactiveScheduler(new_session,'A',CONFIG,self.bot,'42',providers=[],decider=self.decider,clock=lambda:self.now)
        self.assertEqual((await scheduler.check(date(2026,12,1)))['status'],'setup_incomplete')

    def test_timezone_and_invalid_time(self):
        self.assertEqual(parse_time('09:00'), time(9,0))
        with self.assertRaises(ValueError): parse_time('25:00')
        self.assertEqual(scheduled_at(date(2026,3,29),time(2,30)).hour,3)
        current = datetime(2026,12,1,9,0,tzinfo=timezone.utc)
        self.assertEqual(next_daily(current,time(9,0)).date(),date(2026,12,2))


if __name__ == '__main__': unittest.main()
