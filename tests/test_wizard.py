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

from penny.storage.db import PennyDB
from penny.core.session import TelegramSession
from penny.core.dialogs.wizard import Wizard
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
        self.config['bank'] = {'profile': str(ROOT / 'simulation/datasets/profiles/profile_A_config.json'),
                               'history': str(ROOT / 'simulation/datasets/profiles/profile_A.csv')}
        self.clock = patch('penny.core.dialogs.wizard.today', return_value=date(2026, 12, 1))
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def fill_profile(self, wizard):
        asyncio.run(wizard.message('Giuseppe'))
        asyncio.run(wizard.message('employee'))

    def test_revoloot_is_created_and_wizard_resumes(self):
        wizard = Wizard(self.session, 'A', self.config)
        self.fill_profile(wizard)
        wizard = Wizard(self.session, 'A', self.config)
        self.assertEqual(wizard.data['step'], 'source')
        self.assertIn('2000.00', asyncio.run(wizard.message('revoloot')))
        self.assertIn('Setup complete', asyncio.run(wizard.message('confirm')))
        self.assertTrue((self.session.path / 'bank.db').is_file())
        db = PennyDB(self.session.database)
        try:
            self.assertEqual(db.get_balance('A')['balance_cents'], 1293497)
        finally:
            db.close()
        self.assertTrue(Wizard(self.session, 'A', self.config).done)

    def test_csv_is_not_an_initial_bank_source(self):
        wizard = Wizard(self.session, 'A', self.config)
        self.fill_profile(wizard)
        self.assertIn('Revoloot', asyncio.run(wizard.message('csv')))
        self.assertEqual(wizard.data['step'], 'source')
        self.assertFalse((self.session.path / 'bank.db').exists())

    def test_user_can_override_detected_salary(self):
        wizard = Wizard(self.session, 'A', self.config)
        self.fill_profile(wizard)
        self.assertIn('2000.00', asyncio.run(wizard.message('revoloot')))
        self.assertIn('Setup complete', asyncio.run(wizard.message('1800')))
        db = PennyDB(self.session.database)
        try:
            self.assertEqual(db.connection.execute('SELECT expected_monthly_income_cents FROM profiles').fetchone()[0], 180000)
        finally:
            db.close()

    def test_failed_bank_connection_does_not_create_partial_profile(self):
        @asynccontextmanager
        async def offline(_path):
            raise RuntimeError('bank offline')
            yield

        wizard = Wizard(self.session, 'A', self.config)
        self.fill_profile(wizard)
        with patch('penny.core.dialogs.wizard.connect_bank', offline):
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
    from penny.core.dialogs.wizard import Wizard
    root = Path.cwd()
    with tempfile.TemporaryDirectory() as temp:
        session = TelegramSession.open(Path(temp) / "output", None, "A")
        config = {"bank": {"profile": str(root / "simulation/datasets/profiles/profile_A_config.json"), "history": str(root / "simulation/datasets/profiles/profile_A.csv")}}
        wizard = Wizard(session, "A", config)
        async def run():
            for value in ("Test", "employee", "revoloot", "confirm"):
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
        asyncio.run(wizard.message('confirm'))
        handler = TelegramHandlers(self.session, 'A', '42', self.config)
        factory = lambda config, tools, **kwargs: build_graph(config, tools, FakeModel(), FakeGuard(), **kwargs)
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
