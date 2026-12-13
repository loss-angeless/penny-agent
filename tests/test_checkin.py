"""Simulation candidate and legacy-command integration tests."""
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

from penny.storage.db import PennyDB
from penny.core.session import TelegramSession
from penny.telegram_bot.bot import TelegramHandlers
from simulation.runtime.runner import run

ROOT = Path(__file__).resolve().parents[1]


class Decision:
    def __init__(self, status="ready"):
        self.status = status
        self.calls = 0
    async def decide(self, candidate, day):
        self.calls += 1
        return {"status": self.status, "message": "Synthetic check-in"} if self.status == "ready" else {"status": self.status}


class CheckinTests(unittest.TestCase):
    def test_telegram_command_uses_fake_message(self):
        with tempfile.TemporaryDirectory() as temp:
            session = TelegramSession.open(Path(temp) / 'output', None, 'A')
            profile = json.loads((ROOT / 'simulation/datasets/profiles/profile_A_config.json').read_text(encoding='utf-8'))
            db = PennyDB(session.database)
            db.create_profile(profile, profile['account'])
            db.close()
            (session.path / 'wizard.json').write_text('{"step":"done","source":"revoloot"}', encoding='utf-8')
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
                events.append({'day':day,'type':'proactive_candidate','candidate':{'event_id':event,'facts':{'note':'synthetic'}}})
            profile = json.loads((ROOT/'simulation/datasets/profiles/profile_A_config.json').read_text(encoding='utf-8'))
            profile_path = folder/'profile.json'; profile_path.write_text(json.dumps(profile), encoding='utf-8')
            scenario={'profile':'A','profile_file':str(profile_path), 'history_file':str(ROOT/'simulation/datasets/profiles/profile_A.csv'), 'events':events}
            sp=folder/'scenario.yml'; sp.write_text(yaml.safe_dump(scenario),encoding='utf-8')
            config=yaml.safe_load((ROOT/'config/simulation_profile_A.yml').read_text(encoding='utf-8'))
            config['paths']['output']=str(folder/'out'); config['simulation'].update({'scenario':str(sp),'duration_days':7})
            cp=folder/'config.yml'; cp.write_text(yaml.safe_dump(config),encoding='utf-8')
            result=run(cp,agent_factory=lambda *_: None,decider_factory=lambda *_: Decision())
            output=json.loads((result/'events.json').read_text(encoding='utf-8'))
            wakes = [x for x in output if x['type'] == 'proactive_wake']
            self.assertEqual(len(wakes), 21)
            ids = [ident for wake in wakes for ident in wake['response']['selected_ids']]
            self.assertEqual(ids.count('first'), 1)
            self.assertEqual(ids.count('second'), 1)

    def test_simulation_lets_decider_choose_between_multiple_sources(self):
        class ChooseLast:
            async def choose(self, candidates, day, stale, last_sync):
                return {'status': 'ready', 'event_id': candidates[-1]['event_id'], 'message': 'Synthetic check-in'}
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            events = []
            for source in ('finance', 'documents'):
                events.append({'day':1, 'type':'proactive_candidate', 'candidate':{'source':source, 'event_id':'same', 'facts':{'note':'synthetic'}}})
            scenario = {'profile':'A','profile_file':str(ROOT/'simulation/datasets/profiles/profile_A_config.json'), 'history_file':str(ROOT/'simulation/datasets/profiles/profile_A.csv'), 'events':events}
            sp=folder/'scenario.yml'; sp.write_text(yaml.safe_dump(scenario),encoding='utf-8')
            config=yaml.safe_load((ROOT/'config/simulation_profile_A.yml').read_text(encoding='utf-8'))
            config['paths']['output']=str(folder/'out'); config['simulation'].update({'scenario':str(sp),'duration_days':1})
            cp=folder/'config.yml'; cp.write_text(yaml.safe_dump(config),encoding='utf-8')
            result=run(cp,agent_factory=lambda *_: None,decider_factory=lambda *_: ChooseLast())
            events=json.loads((result/'events.json').read_text(encoding='utf-8'))
            wakes = [x['response'] for x in events if x['type'] == 'proactive_wake']
            selected = [ident for wake in wakes for ident in wake['selected_ids']]
            self.assertIn('finance:same', selected)
            self.assertIn('documents:same:2026-12-01', selected)


if __name__ == '__main__':
    unittest.main()
