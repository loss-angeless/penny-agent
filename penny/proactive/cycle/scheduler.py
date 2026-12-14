"""Schedule bank refresh, proactive wakes and delivery."""
from datetime import datetime, timedelta, time, timezone
import asyncio
import json

from penny.proactive.memory import Autonomy
from penny.proactive.cycle.engine import CentralProactive


class CentralScheduler:
    """Schedule bank refresh separately from model wakes."""
    def __init__(self, session, account_id, config, bot, chat_id, *, clock=None, decider=None, resumed=False):
        from penny.proactive.cycle.decision import ProactiveDecision
        self.session, self.account_id, self.config = session, account_id, config
        self.bot, self.chat_id, self.resumed = bot, chat_id, resumed
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.decider = decider or ProactiveDecision(config['model'])

    async def sync(self, db, now):
        # Return whether the ledger is stale and the last successful sync date.
        from penny.bank.client import connect_bank
        from penny.bank.sync import sync_transactions
        from revoloot.store import MockBankStore
        store = Autonomy(db, self.account_id)
        # Sync bank transactions through yesterday.
        cutoff = now.date() - timedelta(days=1)
        try:
            bank_path = self.session.path / 'bank.db'
            if not bank_path.is_file():
                raise FileNotFoundError('Bank database is missing')
            bank_clock = MockBankStore(bank_path)
            try:
                bank_clock.set_date(now.date())
            finally:
                bank_clock.close()
            async with connect_bank(bank_path) as bank:
                await sync_transactions(bank, db, self.account_id, cutoff)
            store.update(last_sync_day=cutoff.isoformat())
            (self.session.path / 'bank_sync.json').write_text(json.dumps({'date': cutoff.isoformat()}), encoding='utf-8')
            return False, cutoff.isoformat()
        except Exception:
            return True, store.state()['last_sync_day']

    async def run(self):
        # The bot starts this loop at launch; it waits for setup to finish.
        from zoneinfo import ZoneInfo
        from penny.proactive.memory import wake_times
        from penny.storage.db import PennyDB
        from penny.core.dialogs.wizard import Wizard
        rome = ZoneInfo('Europe/Rome')
        first = True
        sync_attempt_day = None
        while True:
            now = self.clock().astimezone(rome)
            try:
                if Wizard(self.session, self.account_id, self.config).done:
                    db = PennyDB(self.session.database)
                    try:
                        store = Autonomy(db, self.account_id)
                        state = store.state()
                        sync_due = now.time().replace(tzinfo=None) >= time(1) and state['last_sync_day'] != (now.date() - timedelta(days=1)).isoformat() and sync_attempt_day != now.date()
                        if sync_due:
                            sync_attempt_day = now.date()
                            stale, last = await self.sync(db, now)
                        else:
                            last = state['last_sync_day']
                            stale = not last or last < (now.date() - timedelta(days=1)).isoformat()
                        # Check today's slots and allow a catch-up on session resume.
                        last_wake = datetime.fromisoformat(state['last_wake']) if state['last_wake'] else None
                        slots = [datetime.combine(now.date(), t, rome) for t in wake_times(state['wakes_per_day'])]
                        due = any(slot <= now and (last_wake is None or slot > last_wake) for slot in slots)
                        catchup = first and self.resumed and last_wake is not None and last_wake.date() < now.date()
                        engine = CentralProactive(db, self.account_id, self.session.database, self.decider)
                        if state['enabled'] and (due or catchup):
                            if stale and not sync_due:
                                stale, last = await self.sync(db, now)
                            result = await engine.wake(now, stale, last)
                            with (self.session.path / 'proactive_events.jsonl').open('a', encoding='utf-8') as log:
                                log.write(json.dumps({'time': now.isoformat(), **result}, ensure_ascii=False) + '\n')
                        # Delivery is checked even when no new wake is due.
                        deliveries = await engine.deliver(now, lambda text: self.bot.send_message(chat_id=self.chat_id, text=text))
                        if deliveries:
                            with (self.session.path / 'proactive_events.jsonl').open('a', encoding='utf-8') as log:
                                log.write(json.dumps({'time': now.isoformat(), 'delivery': deliveries}) + '\n')
                    finally:
                        db.close()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                with (self.session.path / 'proactive_events.jsonl').open('a', encoding='utf-8') as log:
                    log.write(json.dumps({'time': now.isoformat(), 'status': 'error', 'error': type(exc).__name__}) + '\n')
            first = False
            await asyncio.sleep(15)
