"""Exercise the setup paths with synthetic data."""
import asyncio
from contextlib import asynccontextmanager
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import date
import yaml

from penny.core.db import PennyDB
from penny.core.session import TelegramSession
from penny.core.wizard import Wizard
from penny.telegram_bot.bot import TelegramHandlers
from penny.agent.graph import build_graph
from test_agent_graph import FakeGuard, FakeModel

ROOT = Path(__file__).resolve().parents[1]


class WizardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.session = TelegramSession.open(self.folder / 'output', None, 'A')
        self.config = yaml.safe_load((ROOT / 'config/normal.yml').read_text(encoding='utf-8'))
        self.config['bank'] = {'profile': str(ROOT / 'simulation/datasets/profile_A_config.json'),
                               'history': str(ROOT / 'simulation/datasets/profile_A.csv')}
        self.clock = patch('penny.core.wizard.today', return_value=date(2026, 12, 1))
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def fill_profile(self, wizard):
        asyncio.run(wizard.message('Giuseppe'))
        asyncio.run(wizard.message('employee'))
        asyncio.run(wizard.message('skip'))

    def test_revoloot_is_created_and_wizard_resumes(self):
        wizard = Wizard(self.session, 'A', self.config)
        self.fill_profile(wizard)
        wizard = Wizard(self.session, 'A', self.config)
        self.assertEqual(wizard.data['step'], 'source')
        self.assertIn('Setup complete', asyncio.run(wizard.message('revoloot')))
        self.assertTrue((self.session.path / 'bank.db').is_file())
        db = PennyDB(self.session.database)
        try:
            self.assertEqual(db.get_balance('A')['balance_cents'], 1293497)
        finally:
            db.close()
        self.assertTrue(Wizard(self.session, 'A', self.config).done)

    def test_partial_csv_needs_confirmation_and_no_bank(self):
        wizard = Wizard(self.session, 'A', self.config)
        self.fill_profile(wizard)
        asyncio.run(wizard.message('csv'))
        with (ROOT / 'simulation/datasets/profile_A.csv').open(encoding='utf-8-sig', newline='') as source:
            reader = csv.DictReader(source)
            row = next(reader)
            headers = reader.fieldnames
        path = self.folder / 'partial.csv'
        with path.open('w', encoding='utf-8', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=headers)
            writer.writeheader()
            writer.writerow(row)
            bad = dict(row, transaction_id='bad', amount_cents='invalid')
            writer.writerow(bad)
        self.assertIn('rejected 1', wizard.receive_csv(path))
        wizard = Wizard(self.session, 'A', self.config)
        self.assertEqual(wizard.data['step'], 'csv_confirm')
        asyncio.run(wizard.message('continue'))
        self.assertIn('Setup complete', asyncio.run(wizard.message('100.00')))
        self.assertFalse((self.session.path / 'bank.db').exists())
        db = PennyDB(self.session.database)
        try:
            self.assertEqual(db.get_balance('A')['balance_cents'], 10000)
        finally:
            db.close()
        self.assertEqual(len(wizard.data['rejected']), 1)

    def test_csv_recovers_empty_profile_left_by_failed_bank_setup(self):
        wizard = Wizard(self.session, 'A', self.config)
        self.fill_profile(wizard)
        seed = json.loads((ROOT / 'simulation/datasets/profile_A_config.json').read_text(encoding='utf-8'))
        db = PennyDB(self.session.database)
        db.create_profile(wizard.profile('A'), seed['account'])
        db.close()
        asyncio.run(wizard.message('csv'))
        wizard.receive_csv(ROOT / 'simulation/datasets/profile_A.csv')
        self.assertIn('Setup complete', asyncio.run(wizard.message('800')))
        db = PennyDB(self.session.database)
        try:
            self.assertEqual(db.get_balance('A')['balance_cents'], 80000)
            self.assertEqual(db.connection.execute('SELECT COUNT(*) FROM transactions').fetchone()[0], 264)
        finally:
            db.close()

    def test_failed_bank_connection_does_not_create_partial_profile(self):
        @asynccontextmanager
        async def offline(_path):
            raise RuntimeError('bank offline')
            yield

        wizard = Wizard(self.session, 'A', self.config)
        self.fill_profile(wizard)
        with patch('penny.core.wizard.connect_bank', offline):
            self.assertIn('Could not set up Revoloot', asyncio.run(wizard.message('revoloot')))
        db = PennyDB(self.session.database)
        try:
            self.assertEqual(db.connection.execute('SELECT COUNT(*) FROM profiles').fetchone()[0], 0)
            self.assertEqual(db.connection.execute('SELECT COUNT(*) FROM transactions').fetchone()[0], 0)
        finally:
            db.close()
        self.assertEqual(wizard.data['step'], 'source')

    def test_revoloot_when_stderr_was_redirected_before_import(self):
        code = '''
import asyncio, contextlib, io, json, tempfile
from pathlib import Path
with contextlib.redirect_stderr(io.StringIO()):
    from penny.core.session import TelegramSession
    from penny.core.wizard import Wizard
    root = Path.cwd()
    with tempfile.TemporaryDirectory() as temp:
        session = TelegramSession.open(Path(temp) / "output", None, "A")
        config = {"bank": {"profile": str(root / "simulation/datasets/profile_A_config.json"), "history": str(root / "simulation/datasets/profile_A.csv")}}
        wizard = Wizard(session, "A", config)
        async def run():
            for value in ("Test", "employee", "skip", "revoloot"):
                result = await wizard.message(value)
            assert wizard.done, result
        asyncio.run(run())
'''
        result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_telegram_graph_history_and_bank_unavailable(self):
        wizard = Wizard(self.session, 'A', self.config)
        self.fill_profile(wizard)
        asyncio.run(wizard.message('revoloot'))
        handler = TelegramHandlers(self.session, 'A', '42', self.config)
        factory = lambda config, tools: build_graph(config, tools, FakeModel(), FakeGuard())
        with patch('penny.telegram_bot.bot.build_graph', side_effect=factory), \
                patch('penny.telegram_bot.bot.today', return_value=date(2026, 12, 1)):
            reply = asyncio.run(handler.ask_agent('What is my balance?', wizard))
            self.assertIn('bank data is ready', reply)
            self.assertTrue((self.session.path / 'conversation.json').is_file())
            (self.session.path / 'bank.db').rename(self.session.path / 'bank.backup')
            reply = asyncio.run(handler.ask_agent('What is my balance?', wizard))
            self.assertIn('out of date', reply)
            self.assertIn('2026-12-01', reply)


if __name__ == '__main__':
    unittest.main()
