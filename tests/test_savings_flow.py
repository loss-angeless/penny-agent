import asyncio
from datetime import date, datetime, timedelta
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from penny.bank.client import connect_bank
from penny.core.dialogs.savings import Savings
from penny.core.session import TelegramSession
from penny.proactive.cycle.scheduler import CentralProactive
from penny.proactive.cycle.decision import ProactiveDecision
from penny.bank.ingestion import read_transactions
from penny.storage.db import PennyDB
from penny.telegram_bot.bot import TelegramHandlers
from revoloot.bootstrap import create_bank
from revoloot.store import MockBankStore


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / 'simulation/datasets/profiles/profile_A_config.json'
HISTORY = ROOT / 'simulation/datasets/profiles/profile_A.json'


def make_session(tmp_path):
    session = TelegramSession.open(tmp_path / 'runs', None, 'A')
    profile = json.loads(PROFILE.read_text(encoding='utf-8'))
    db = PennyDB(session.database)
    db.create_profile(profile, profile['account'])
    db.close()
    (session.path / 'wizard.json').write_text('{"step":"done","source":"revoloot"}', encoding='utf-8')
    create_bank(session.path / 'bank.db', PROFILE, HISTORY, date(2026, 12, 1))
    return session


def test_telegram_savings_confirmation_and_cancel(tmp_path):
    session = make_session(tmp_path)
    handler = TelegramHandlers(session, 'A', '42', {'mode': 'normal'})

    async def send(text):
        msg = SimpleNamespace(text=text, reply_text=AsyncMock())
        update = SimpleNamespace(effective_chat=SimpleNamespace(id=42, type='private'), effective_message=msg)
        await handler.message(update, None)
        return msg.reply_text.await_args.args[0]

    async def exercise():
        assert '/savings' in await send('/help')
        assert 'Savings balance: 0.00 EUR' in await send('/savings')
        assert 'amount' in await send('deposit')
        assert 'confirm' in await send('100')
        bank = MockBankStore(session.path / 'bank.db')
        assert bank.get_savings('A')['balance_cents'] == 0
        bank.close()
        assert 'cancelled' in await send('cancel')
        await send('/savings'); await send('deposit'); await send('100')
        assert 'completed' in await send('confirm')
        await send('/savings'); await send('withdraw'); await send('40')
        assert 'completed' in await send('confirm')
        bank = MockBankStore(session.path / 'bank.db')
        assert bank.get_savings('A')['balance_cents'] == 6000
        bank.close()
        db = PennyDB(session.database)
        assert db.connection.execute('SELECT SUM(amount_cents) FROM savings_transfers').fetchone()[0] == 6000
        db.close()

    with patch('penny.telegram_bot.bot.today', return_value=date(2026, 12, 1)):
        asyncio.run(exercise())


def test_proactive_proposal_is_weekly_delivered_and_confirmed(tmp_path):
    session = make_session(tmp_path)
    db = PennyDB(session.database)
    savings = Savings(db, 'A')
    with db.connection:
        db.connection.execute('INSERT INTO savings_settings VALUES (?,1)', ('A',))

    class Decider:
        async def suggest_savings(self, db, account_id, day):
            return 2500

    async def exercise():
        now = datetime(2026, 12, 1, 9, tzinfo=ZoneInfo('Europe/Rome'))
        engine = CentralProactive(db, 'A', session.database, Decider(), providers=[])
        assert (await engine.wake(now, stale=True))['outbox_id'] is None
        engine.store.update(enabled=0)
        assert (await engine.wake(now))['status'] == 'paused'
        engine.store.update(enabled=1)
        proposal = await engine.wake(now)
        assert proposal['decision'] == 'ready' and proposal['outbox_id']
        assert (await engine.wake(now + timedelta(hours=1)))['outbox_id'] is None
        messages = []
        async def send(text): messages.append(text)
        assert (await engine.deliver(now, send))[0]['status'] == 'sent'
        assert '25.00 EUR' in messages[0] and '/savings' in messages[0]
        async with connect_bank(session.path / 'bank.db') as bank:
            assert 'Suggested transfer: 25.00 EUR' in await savings.handle('/savings', bank, now.date())
            assert 'completed' in await savings.handle('confirm', bank, now.date())
        assert (await engine.wake(now + timedelta(days=1)))['outbox_id'] is None
        assert (await engine.wake(now + timedelta(days=7)))['outbox_id']
        bank = MockBankStore(session.path / 'bank.db')
        assert bank.get_savings('A')['balance_cents'] == 2500
        bank.close()

    try:
        asyncio.run(exercise())
    finally:
        db.close()


def test_model_suggestion_uses_financial_tools_and_checks_amount(tmp_path):
    session = make_session(tmp_path)
    db = PennyDB(session.database)
    rows, _ = read_transactions(HISTORY)
    db.import_transactions('A', rows, 'mock_bank')

    class Model:
        def __init__(self, value): self.value = value
        async def ainvoke(self, messages):
            data = json.loads(messages[-1].content)
            assert data['recent_report']['transaction_count'] > 0
            assert 'balance_display' in data['balance']
            return SimpleNamespace(content=json.dumps(self.value))

    async def exercise():
        good = ProactiveDecision({}, model=Model({'propose': True, 'amount_cents': 1500}))
        assert await good.suggest_savings(db, 'A', date(2026, 12, 1)) == 1500
        silent = ProactiveDecision({}, model=Model({'propose': False, 'amount_cents': 0}))
        assert await silent.suggest_savings(db, 'A', date(2026, 12, 1)) is None
        bad = ProactiveDecision({}, model=Model({'propose': True, 'amount_cents': 999999999}))
        import pytest
        with pytest.raises(ValueError):
            await bad.suggest_savings(db, 'A', date(2026, 12, 1))

    try:
        asyncio.run(exercise())
    finally:
        db.close()


def test_uncertain_transfer_cannot_be_changed_or_cancelled(tmp_path):
    session = make_session(tmp_path)
    db = PennyDB(session.database)
    savings = Savings(db, 'A')
    savings.set_draft('confirm', 'to_savings', 2000, 'stable-id')

    async def exercise():
        with patch('penny.core.dialogs.savings.call_bank', new=AsyncMock(side_effect=ConnectionError('lost reply'))):
            import pytest
            with pytest.raises(ConnectionError):
                await savings.handle('confirm', object())
        assert savings.draft()['step'] == 'executing'
        assert 'retry safely' in await savings.handle('cancel', None)
        assert 'retry safely' in await savings.handle('change', None)
        async with connect_bank(session.path / 'bank.db') as bank:
            assert 'completed' in await savings.handle('confirm', bank)

    try:
        asyncio.run(exercise())
    finally:
        db.close()
