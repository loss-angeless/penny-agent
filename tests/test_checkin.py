"""Check-in settings and notifications are isolated and capped by calendar week."""
import asyncio
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from unittest.mock import AsyncMock

import yaml

from penny.core.checkin import Checkin, CheckinDecision, evaluate_candidate
from langchain_core.messages import AIMessage
from penny.core.db import PennyDB
from penny.core.session import TelegramSession
from penny.telegram_bot.bot import TelegramHandlers
from simulation.runner import run

ROOT = Path(__file__).resolve().parents[1]


class Decision:
    def __init__(self, status="ready"):
        self.status = status
        self.calls = 0
    async def decide(self, candidate, day):
        self.calls += 1
        return {"status": self.status, "message": "Synthetic check-in"} if self.status == "ready" else {"status": self.status}


class CheckinTests(unittest.TestCase):
    def setUp(self):
        self.db = PennyDB()
        self.addCleanup(self.db.close)
        self.db.initialize()
        profile = json.loads((ROOT / 'simulation/datasets/profile_A_config.json').read_text(encoding='utf-8'))
        self.db.create_profile(profile, profile['account'])
        self.checkin = Checkin(self.db, 'A')

    def activate(self, maximum='1'):
        self.checkin.handle('/checkin')
        self.checkin.handle('enable')
        self.checkin.handle(maximum)

    def test_setup_resume_change_and_pause(self):
        self.assertEqual(self.checkin.eligibility(date(2026, 12, 1), 'x'), 'disabled')
        self.checkin.handle('/checkin')
        self.checkin.handle('enable')
        reloaded = Checkin(self.db, 'A')
        self.assertEqual(reloaded.state()['wizard_step'], 'limit_enable')
        self.assertIn('whole number', reloaded.handle('0'))
        reloaded.handle('10')
        self.assertEqual(reloaded.state()['weekly_limit'], 10)
        reloaded.handle('/checkin')
        reloaded.handle('limit')
        reloaded.handle('3')
        reloaded.handle('/checkin')
        reloaded.handle('pause')
        self.assertFalse(reloaded.state()['enabled'])
        self.assertEqual(reloaded.state()['weekly_limit'], 3)
        reloaded.handle('/checkin')
        reloaded.handle('enable')
        self.assertTrue(reloaded.state()['enabled'])

    def test_settings_survive_database_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'state.db'
            profile = json.loads((ROOT / 'simulation/datasets/profile_A_config.json').read_text(encoding='utf-8'))
            db = PennyDB(path)
            db.initialize()
            db.create_profile(profile, profile['account'])
            checkin = Checkin(db, 'A')
            checkin.handle('/checkin')
            checkin.handle('enable')
            db.close()
            db = PennyDB(path)
            try:
                checkin = Checkin(db, 'A')
                self.assertEqual(checkin.state()['wizard_step'], 'limit_enable')
                checkin.handle('4')
            finally:
                db.close()
            db = PennyDB(path)
            try:
                self.assertEqual(Checkin(db, 'A').state()['weekly_limit'], 4)
                self.assertTrue(Checkin(db, 'A').state()['enabled'])
            finally:
                db.close()

    def test_limits_dedup_skips_and_week_reset(self):
        self.activate()
        day = date(2026, 12, 1)
        event = {'event_id': 'a', 'facts': {'kind': 'synthetic'}}
        skip = Decision('skipped')
        self.assertEqual(asyncio.run(evaluate_candidate(self.checkin, skip, day, event))['status'], 'skipped')
        decider = Decision()
        self.assertEqual(asyncio.run(evaluate_candidate(self.checkin, decider, day, event))['status'], 'recorded')
        self.assertEqual(asyncio.run(evaluate_candidate(self.checkin, decider, day, event))['status'], 'duplicate')
        other = {'event_id': 'b', 'facts': {}}
        self.assertEqual(asyncio.run(evaluate_candidate(self.checkin, decider, day, other))['status'], 'limit_reached')
        self.assertEqual(asyncio.run(evaluate_candidate(self.checkin, decider, date(2026, 12, 7), other))['status'], 'recorded')
        self.assertEqual(decider.calls, 2)

    def test_profiles_have_independent_settings_and_limits(self):
        profile = json.loads((ROOT / 'simulation/datasets/profile_B_config.json').read_text(encoding='utf-8'))
        self.db.create_profile(profile, profile['account'])
        second = Checkin(self.db, 'B')
        self.activate()
        self.assertEqual(second.eligibility(date(2026, 12, 1), 'same'), 'disabled')
        second.handle('/checkin')
        second.handle('enable')
        second.handle('1')
        event = {'event_id': 'same', 'facts': {}}
        self.assertEqual(asyncio.run(evaluate_candidate(self.checkin, Decision(), date(2026, 12, 1), event))['status'], 'recorded')
        self.assertEqual(asyncio.run(evaluate_candidate(second, Decision(), date(2026, 12, 1), event))['status'], 'recorded')

    def test_no_candidate_or_bad_decision_consumes_quota(self):
        self.activate()
        day = date(2026, 12, 1)
        invalid = asyncio.run(evaluate_candidate(self.checkin, Decision(), day, {'facts': {}}))
        self.assertEqual(invalid['status'], 'error')
        event = {'event_id': 'x', 'facts': {}}
        self.assertEqual(asyncio.run(evaluate_candidate(self.checkin, Decision('blocked'), day, event))['status'], 'blocked')
        self.assertEqual(self.checkin.eligibility(day, 'x'), 'eligible')

    def test_fake_delivery_failure_does_not_consume_quota(self):
        self.activate()
        day = date(2026, 12, 1)
        event = {'event_id': 'fake-delivery', 'facts': {'note': 'synthetic'}}
        bot = SimpleNamespace(send_message=AsyncMock(side_effect=RuntimeError('delivery failed')))
        async def send_fake(message):
            await bot.send_message(chat_id=42, text=message)
        result = asyncio.run(evaluate_candidate(self.checkin, Decision(), day, event, send_fake))
        self.assertEqual(result['reason'], 'delivery_failed')
        self.assertEqual(self.checkin.eligibility(day, event['event_id']), 'eligible')
        bot.send_message = AsyncMock()
        result = asyncio.run(evaluate_candidate(self.checkin, Decision(), day, event, send_fake))
        bot.send_message.assert_awaited_once_with(chat_id=42, text='Synthetic check-in')
        self.assertEqual(result['status'], 'recorded')

    def test_decision_is_checked_before_recording(self):
        class FakeDecisionModel:
            def __init__(self):
                self.calls = 0
            async def ainvoke(self, _messages):
                self.calls += 1
                if self.calls == 1:
                    return AIMessage(content='{"send":true,"message":"Buy this stock."}')
                return AIMessage(content='{"decision":"block","reason":"specific investment"}')
        self.activate()
        event = {'event_id': 'unsafe', 'facts': {'note': 'synthetic'}}
        result = asyncio.run(evaluate_candidate(self.checkin, CheckinDecision({}, FakeDecisionModel()), date(2026, 12, 1), event))
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(self.checkin.eligibility(date(2026, 12, 1), 'unsafe'), 'eligible')

    def test_telegram_command_uses_fake_message(self):
        with tempfile.TemporaryDirectory() as temp:
            session = TelegramSession.open(Path(temp) / 'output', None, 'A')
            profile = json.loads((ROOT / 'simulation/datasets/profile_A_config.json').read_text(encoding='utf-8'))
            db = PennyDB(session.database)
            db.create_profile(profile, profile['account'])
            db.close()
            (session.path / 'wizard.json').write_text('{"step":"done","source":"csv"}', encoding='utf-8')
            handler = TelegramHandlers(session, 'A', '42', {'mode':'normal'})
            message = SimpleNamespace(text='/checkin', reply_text=AsyncMock())
            update = SimpleNamespace(effective_chat=SimpleNamespace(id=42, type='private'), effective_message=message)
            asyncio.run(handler.message(update, None))
            self.assertIn('/menu', message.reply_text.await_args.args[0])

    def test_simulation_uses_daily_candidates_without_telegram(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            events = []
            for day, event in ((1,'first'), (2,'first'), (3,'second'), (7,'second')):
                events.append({'day':day,'type':'checkin_candidate','candidate':{'event_id':event,'facts':{'note':'synthetic'}}})
            profile = json.loads((ROOT/'simulation/datasets/profile_A_config.json').read_text(encoding='utf-8'))
            profile['proactive']['budget']['weekly_limit'] = 1
            profile['proactive']['report']['enabled'] = 0
            profile_path = folder/'profile.json'; profile_path.write_text(json.dumps(profile), encoding='utf-8')
            scenario={'profile':'A','profile_file':str(profile_path), 'history_file':str(ROOT/'simulation/datasets/profile_A.csv'), 'events':events}
            sp=folder/'scenario.yml'; sp.write_text(yaml.safe_dump(scenario),encoding='utf-8')
            config=yaml.safe_load((ROOT/'config/simulation.yml').read_text(encoding='utf-8'))
            config['paths']['output']=str(folder/'out'); config['simulation'].update({'scenario':str(sp),'duration_days':7})
            cp=folder/'config.yml'; cp.write_text(yaml.safe_dump(config),encoding='utf-8')
            result=run(cp,agent_factory=lambda *_: None,decider_factory=lambda *_: Decision())
            output=json.loads((result/'events.json').read_text(encoding='utf-8'))
            self.assertEqual([x['response']['status'] for x in output if x['type']=='checkin' and x['feature']=='budget'], ['recorded','duplicate','limit_reached','no_candidate','no_candidate','no_candidate','recorded'])

    def test_simulation_lets_decider_choose_between_multiple_sources(self):
        class ChooseLast:
            async def choose(self, candidates, day, stale, last_sync):
                return {'status': 'ready', 'event_id': candidates[-1]['event_id'], 'message': 'Synthetic check-in'}
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            events = []
            for source in ('finance', 'documents'):
                events.append({'day':1, 'type':'checkin_candidate', 'candidate':{'source':source, 'event_id':'same', 'facts':{'note':'synthetic'}}})
            scenario = {'profile':'A','profile_file':str(ROOT/'simulation/datasets/profile_A_config.json'), 'history_file':str(ROOT/'simulation/datasets/profile_A.csv'), 'events':events}
            sp=folder/'scenario.yml'; sp.write_text(yaml.safe_dump(scenario),encoding='utf-8')
            config=yaml.safe_load((ROOT/'config/simulation.yml').read_text(encoding='utf-8'))
            config['paths']['output']=str(folder/'out'); config['simulation'].update({'scenario':str(sp),'duration_days':1})
            cp=folder/'config.yml'; cp.write_text(yaml.safe_dump(config),encoding='utf-8')
            result=run(cp,agent_factory=lambda *_: None,decider_factory=lambda *_: ChooseLast())
            events=json.loads((result/'events.json').read_text(encoding='utf-8'))
            decisions={x['feature']: x['response'] for x in events if x['type']=='checkin'}
            self.assertEqual((decisions['budget']['status'], decisions['budget']['event_id']), ('recorded', 'finance:same'))
            self.assertEqual((decisions['documents']['status'], decisions['documents']['event_id']), ('recorded', 'documents:same'))


if __name__ == '__main__':
    unittest.main()
