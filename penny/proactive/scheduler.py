"""One shared proactive decision and durable outbox per wake."""
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4
import asyncio
from datetime import time

from penny.proactive.memory import Autonomy
from penny.proactive.decision import CheckContext, get_providers, normalize_candidate


class CentralProactive:
    def __init__(self, db, account_id, database, decider, providers=None):
        self.db, self.account_id, self.database = db, account_id, database
        self.decider = decider
        self.providers = tuple(get_providers() if providers is None else providers)
        self.store = Autonomy(db, account_id)
        from penny.core.savings import Savings
        self.savings = Savings(db, account_id)
        from penny.proactive.commitments import Commitments
        self.commitments = Commitments(db, account_id)
        db.connection.executescript('''
            CREATE TABLE IF NOT EXISTS central_outbox (
                id TEXT PRIMARY KEY, account_id TEXT NOT NULL, message TEXT NOT NULL,
                event_ids TEXT NOT NULL, reminder_ids TEXT NOT NULL,
                status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                next_attempt_at TEXT, possibly_sent INTEGER NOT NULL DEFAULT 0,
                base_message TEXT
            );
            CREATE TABLE IF NOT EXISTS central_handled (
                account_id TEXT NOT NULL, event_id TEXT NOT NULL,
                status TEXT NOT NULL, PRIMARY KEY(account_id, event_id)
            );
            CREATE TABLE IF NOT EXISTS threshold_reviews (
                account_id TEXT NOT NULL, event_id TEXT NOT NULL,
                reviewed_day TEXT NOT NULL, spent_cents INTEGER NOT NULL,
                PRIMARY KEY(account_id, event_id)
            );
        ''')
        columns = {row[1] for row in db.connection.execute('PRAGMA table_info(central_outbox)')}
        if 'base_message' not in columns:
            db.connection.execute('ALTER TABLE central_outbox ADD COLUMN base_message TEXT')
            db.connection.commit()

    def known(self, event_id):
        if self.db.connection.execute(
            'SELECT 1 FROM central_handled WHERE account_id=? AND event_id=?',
            (self.account_id, event_id),
        ).fetchone():
            return True

        parts = event_id.split(':')
        if (len(parts) != 5 or parts[:2] != ['documents', 'deadline']
                or not parts[4].startswith('stage-')):
            return False
        try:
            stage_days = int(parts[4][len('stage-'):])
            due_date = datetime.fromisoformat(parts[3]).date()
        except ValueError:
            return False
        prefix = ':'.join(parts[:4]) + ':'
        legacy = self.db.connection.execute(
            'SELECT event_id FROM central_handled WHERE account_id=? AND status IN (?,?) '
            'AND substr(event_id,1,?)=?',
            (self.account_id, 'reserved', 'sent', len(prefix), prefix),
        ).fetchall()
        for row in legacy:
            legacy_parts = row['event_id'].split(':')
            if len(legacy_parts) != 5:
                continue
            try:
                checked_date = datetime.fromisoformat(legacy_parts[4]).date()
            except ValueError:
                continue
            days_until_due = (due_date - checked_date).days
            legacy_stage = next(
                (stage for stage in (1, 3, 7) if days_until_due <= stage),
                None,
            )
            if legacy_stage == stage_days:
                return True
        return False

    def _obsolete_document_events(self, event_ids, current_date):
        profile_id = self.db.get_account_info(self.account_id)['profile_id']
        obsolete = {}
        for event_id in event_ids:
            parts = event_id.split(':')
            if len(parts) != 5 or parts[:2] != ['documents', 'deadline']:
                continue
            _, _, document_id, due_date, _ = parts
            row = self.db.connection.execute(
                "SELECT document_type, due_date, status, payment_status FROM documents "
                "WHERE document_id=? AND profile_id=?",
                (document_id, profile_id),
            ).fetchone()
            if row is None or row['document_type'] != 'bill' or row['status'] != 'confirmed' or row['due_date'] != due_date:
                obsolete[event_id] = 'document_changed'
            elif row['payment_status'] == 'paid':
                obsolete[event_id] = 'document_paid'
            elif due_date < current_date.isoformat():
                obsolete[event_id] = 'deadline_passed'
        return obsolete

    async def wake(self, now, stale=False, last_sync=None, manual_candidates=()):
        settings = self.store.state()
        if not settings['enabled']:
            return {'status': 'paused'}
        # Explicit user commitments have priority over autonomous observations.
        from penny.finance.repository import FinancialRepository
        budget = FinancialRepository(self.db, self.account_id).financial_check(now.date().isoformat())['budget_status']
        due = [item for item in self.commitments.due(now, budget) if not self.known(item['event_id'])]
        for reminder in self.store.due(now):
            ident = 'reminder:' + reminder['reminder_id']
            if not self.known(ident):
                due.insert(0, {'kind': 'reminder', 'event_id': ident, 'occurrence': reminder['due_at'],
                            'payload': {'description': reminder['description']}})
        due.sort(key=lambda item: (0 if item['kind'] == 'reminder' else 1, item['occurrence']))
        if due:
            item = due[0]
            try:
                prepared = await self.decider.prepare_commitment(item, self.db, self.account_id, now.date(), stale, last_sync)
            except Exception as exc:
                prepared = {'status': 'error', 'reason': type(exc).__name__}
            outbox_id = None
            if prepared.get('status') == 'ready' and prepared.get('message'):
                outbox_id = uuid4().hex
                with self.db.connection:
                    existing = self.db.connection.execute('SELECT 1 FROM central_handled WHERE account_id=? AND event_id=?',
                                                          (self.account_id, item['event_id'])).fetchone()
                    if not existing:
                        self.db.connection.execute('INSERT INTO central_outbox(id,account_id,message,event_ids,reminder_ids,status,base_message) VALUES (?,?,?,?,?,?,?)',
                            (outbox_id, self.account_id, prepared['message'], json.dumps([item['event_id']]), '[]', 'pending', prepared['message']))
                        self.db.connection.execute("INSERT INTO central_handled VALUES (?,?,'reserved')", (self.account_id, item['event_id']))
                    else:
                        outbox_id = None
            result = {'status': 'checked', 'decision': prepared.get('status'), 'reason': prepared.get('reason', 'commitment'),
                      'candidates': [], 'candidate_ids': [], 'selected_ids': [item['event_id']] if outbox_id else [],
                      'selected': item['event_id'] if outbox_id else None, 'outbox_id': outbox_id,
                      'reminders': [], 'errors': [], 'commitment': item['event_id'],
                      'checks': prepared.get('checks', [])}
            self.store.record(now, result)
            return result
        context = CheckContext(self.account_id, now.date(), self.database, stale, last_sync, stale)
        candidates, errors = [], []
        for provider in self.providers:
            try:
                candidates.extend(await provider.collect(context))
            except Exception as exc:
                errors.append(f'{type(provider).__name__}: {type(exc).__name__}')
        candidates.extend(manual_candidates)
        items = []
        for value in candidates:
            try:
                item = normalize_candidate(value, allow_legacy=True)
                if item.get('source') == 'documents':
                    if not item['event_id'].rsplit(':', 1)[-1].startswith('stage-'):
                        item['event_id'] += ':' + now.date().isoformat()
                if item.get('feature') == 'budget' and type(item['facts'].get('spent_cents')) is int:
                    reviewed = self.db.connection.execute(
                        'SELECT reviewed_day, spent_cents FROM threshold_reviews WHERE account_id=? AND event_id=?',
                        (self.account_id, item['event_id'])).fetchone()
                    if reviewed and (reviewed['reviewed_day'] >= now.date().isoformat()
                                     or reviewed['spent_cents'] == item['facts']['spent_cents']):
                        continue
                if not self.known(item['event_id']):
                    items.append(item)
            except ValueError:
                errors.append('invalid_candidate')
        reminders = []
        decision = {'status': 'no_candidate'}
        if items or hasattr(self.decider, 'model'):
            try:
                from penny.proactive.decision import ProactiveDecision
                if isinstance(self.decider, ProactiveDecision):
                    from penny.agent.tools.finance_tools import finance_tools
                    from penny.agent.tools.bank_tools import bank_tools
                    from penny.agent.tools.document_tools import document_tools
                    from penny.agent.tools.skills_tools import read_skill
                    from penny.core.preferences import Preferences
                    budget = Preferences(self.db, self.account_id).state('budget')['enabled']
                    history = self.store.history()
                    delivered = self.db.connection.execute(
                        "SELECT message FROM central_outbox WHERE account_id=? AND status='sent' ORDER BY rowid DESC LIMIT 15",
                        (self.account_id,)).fetchall()
                    self.decider.known = self.known
                    # A compact, explicit history: when an area was checked, what was
                    # used, the outcome and the last facts communicated by that wake.
                    recent_checks = []
                    for row in history:
                        details = row['details']
                        trace = details.get('tool_trace') or []
                        areas = [call.get('arguments', {}).get('name') for call in trace
                                 if call.get('name') == 'choose_area' and call.get('status') == 'success']
                        checks = [{'tool': call.get('name'), 'arguments': call.get('arguments', {}),
                                   'status': call.get('status'), 'fact_count': call.get('fact_count')}
                                  for call in trace if call.get('name') not in ('choose_area', 'finish_wake')]
                        recent_checks.append({'time': row['occurred_at'], 'areas': areas,
                                              'outcome': details.get('reason') or details.get('decision'),
                                              'tools': checks[:5], 'selected_facts': details.get('selected_facts', [])[:3]})
                    self.decider.wake_context = {
                        'local_time': now.isoformat(), 'budget_enabled': bool(budget),
                        'style': settings['response_preference'], 'recent_checks': recent_checks,
                        'delivered': [row[0][:400] for row in delivered],
                        'delivered_note': 'Each message is capped at 400 characters; longer messages may be incomplete.',
                    }
                    clock = {'date': now.date()}
                    recent = [tool for tool in bank_tools(self.db, None, self.account_id, clock)
                              if tool.name == 'get_recent_transactions']
                    self.decider.wake_tools = finance_tools(self.db, None, self.account_id, clock) + recent + document_tools(self.db, self.account_id, clock) + [read_skill]
                    if not budget:
                        self.decider.wake_tools = [t for t in self.decider.wake_tools if t.name != 'get_budget_status']
                if hasattr(self.decider, 'choose'):
                    decision = await self.decider.choose(items, now.date(), stale, last_sync)
                    if isinstance(self.decider, ProactiveDecision):
                        items.extend(decision.get('discoveries', []))
                else:
                    decision = await self.decider.decide(items[0], now.date())
                    if decision.get('status') == 'ready':
                        decision = {**decision, 'event_id': items[0]['event_id']}
            except Exception as exc:
                decision = {'status': 'error', 'reason': 'decision_unavailable'}
                errors.append(type(exc).__name__)
        selected_ids = decision.get('event_ids') or ([decision.get('event_id')] if decision.get('event_id') else []) if decision.get('status') == 'ready' else []
        if not isinstance(selected_ids, list) or any(ident not in {item['event_id'] for item in items} for ident in selected_ids):
            selected_ids = []
        text = decision.get('message', '').strip() if selected_ids and isinstance(decision.get('message'), str) else ''
        if not text:
            selected_ids = []
        savings_proposal = None
        week = now.date().strftime('%G-W%V')
        enabled = self.db.connection.execute('SELECT enabled FROM savings_settings WHERE account_id=?', (self.account_id,)).fetchone()
        already = self.db.connection.execute('SELECT 1 FROM savings_proposals WHERE account_id=? AND week=?', (self.account_id, week)).fetchone()
        if (not text and not reminders and not stale and enabled and enabled[0] and not already
                and self.savings.draft() is None and hasattr(self.decider, 'suggest_savings')):
            try:
                amount = await self.decider.suggest_savings(self.db, self.account_id, now.date())
                if type(amount) is int and 0 < amount <= self.db.get_balance(self.account_id)['balance_cents']:
                    from penny.agent.tools.bank_tools import money
                    savings_proposal = amount
                    ident = 'savings:proposal:' + week
                    selected_ids = [ident]
                    text = f'Savings idea: consider setting aside {money(amount)}. Use /savings to review the proposal.'
                    items.append({'event_id': ident, 'source': 'savings', 'feature': 'savings',
                                  'facts': {'suggested_amount_display': money(amount)}})
                    decision = {'status': 'ready', 'reason': 'savings_proposal'}
            except Exception as exc:
                errors.append('savings_proposal: ' + type(exc).__name__)
        parts = [text] if text else []
        if reminders:
            parts.append('Financial reminders:\n' + '\n'.join('- ' + item['description'] + ' (' + item['due_at'].replace('T', ' ') + ')' for item in reminders))
        ids = selected_ids + ['reminder:' + r['reminder_id'] for r in reminders]
        with self.db.connection:
            if decision.get('status') in ('ready', 'skipped'):
                for item in items:
                    spent = item['facts'].get('spent_cents')
                    if item.get('feature') == 'budget' and item['event_id'] not in selected_ids and type(spent) is int:
                        self.db.connection.execute('INSERT OR REPLACE INTO threshold_reviews VALUES (?,?,?,?)',
                                                   (self.account_id, item['event_id'], now.date().isoformat(), spent))
            if savings_proposal is not None:
                self.db.connection.execute('INSERT INTO savings_proposals VALUES (?,?,?,?)',
                                           (self.account_id, week, savings_proposal, 'queued'))
            # A report that the model intentionally declined is not offered again.
            if decision.get('status') in ('ready', 'skipped'):
                for item in items:
                    if item.get('feature') == 'report' and item['event_id'] not in selected_ids:
                        self.db.connection.execute("INSERT OR IGNORE INTO central_handled VALUES (?,?,'skipped')", (self.account_id, item['event_id']))
            if parts:
                outbox_id = uuid4().hex
                self.db.connection.execute('INSERT INTO central_outbox(id,account_id,message,event_ids,reminder_ids,status,base_message) VALUES (?,?,?,?,?,?,?)',
                    (outbox_id, self.account_id, '\n\n'.join(parts), json.dumps(ids), json.dumps([r['reminder_id'] for r in reminders]), 'pending', text))
                for ident in ids:
                    self.db.connection.execute("INSERT OR IGNORE INTO central_handled VALUES (?,?,'reserved')", (self.account_id, ident))
            else:
                outbox_id = None
        result = {'status': 'checked', 'candidates': items, 'candidate_ids': [i['event_id'] for i in items], 'decision': decision.get('status'),
                  'selected': selected_ids[0] if selected_ids else None, 'selected_ids': selected_ids, 'reminders': [r['reminder_id'] for r in reminders], 'outbox_id': outbox_id, 'errors': errors}
        result.update({k: decision[k] for k in ('reason', 'tool_trace', 'checks', 'selected_facts', 'discovery_summary', 'selection_diagnostics') if k in decision})
        self.store.record(now, result)
        return result

    async def deliver(self, now, send):
        if not self.store.state()['enabled']:
            return []
        utc = now.astimezone(timezone.utc)
        with self.db.connection:
            self.db.connection.execute("UPDATE central_outbox SET status='uncertain',possibly_sent=1 WHERE account_id=? AND status='in_flight'", (self.account_id,))
            self.db.connection.execute("UPDATE central_outbox SET status='uncertain' WHERE account_id=? AND status='retry' AND possibly_sent=1", (self.account_id,))
        rows = self.db.connection.execute("SELECT * FROM central_outbox WHERE account_id=? AND status IN ('pending','retry') AND attempts<3 AND (next_attempt_at IS NULL OR next_attempt_at<=?) ORDER BY rowid", (self.account_id, utc.isoformat())).fetchall()
        results = []
        for row in rows:
            reminder_ids = json.loads(row['reminder_ids'])
            event_ids = json.loads(row['event_ids'])
            message = row['message']
            old_questions = [ident for ident in event_ids if ident.startswith('question:')]
            if old_questions:
                # Drop the obsolete question, releasing any combined reminder for a later wake.
                with self.db.connection:
                    self.db.connection.execute("UPDATE central_outbox SET status='cancelled', next_attempt_at=NULL WHERE id=?", (row['id'],))
                    for ident in event_ids:
                        if ident in old_questions:
                            self.db.connection.execute("UPDATE central_handled SET status='skipped' WHERE account_id=? AND event_id=?", (self.account_id, ident))
                        else:
                            self.db.connection.execute("DELETE FROM central_handled WHERE account_id=? AND event_id=? AND status='reserved'", (self.account_id, ident))
                results.append({'id': row['id'], 'status': 'cancelled', 'reason': 'proactive_question_disabled'})
                continue
            legacy_reports = [ident for ident in event_ids if ident.startswith('finance:') and ':report:' in ident]
            if legacy_reports:
                # The old fixed report period is not consent for a recurring report.
                # Requeue other contents separately instead of sending the combined stale text.
                with self.db.connection:
                    self.db.connection.execute("UPDATE central_outbox SET status='cancelled' WHERE id=?", (row['id'],))
                    for ident in event_ids:
                        if ident in legacy_reports:
                            self.db.connection.execute("UPDATE central_handled SET status='skipped' WHERE account_id=? AND event_id=?", (self.account_id, ident))
                        else:
                            self.db.connection.execute("DELETE FROM central_handled WHERE account_id=? AND event_id=? AND status='reserved'", (self.account_id, ident))
                    for ident in reminder_ids:
                        self.db.connection.execute("DELETE FROM central_handled WHERE account_id=? AND event_id=? AND status='reserved'", (self.account_id, 'reminder:' + ident))
                results.append({'id': row['id'], 'status': 'cancelled', 'reason': 'legacy_report_disabled'})
                continue
            obsolete_commitments = []
            for ident in event_ids:
                if ident.startswith('commitment:'):
                    commitment_id = ident.split(':', 2)[1]
                    active = self.db.connection.execute("SELECT 1 FROM user_commitments WHERE account_id=? AND id=? AND status='active'", (self.account_id, commitment_id)).fetchone()
                    if not active: obsolete_commitments.append(ident)
                elif ident.startswith('reminder:'):
                    active = self.db.connection.execute("SELECT due_at FROM autonomy_reminders WHERE account_id=? AND reminder_id=? AND status='pending'", (self.account_id, ident[len('reminder:'):])).fetchone()
                    if not active or datetime.fromisoformat(active['due_at']) > now.replace(tzinfo=None):
                        obsolete_commitments.append(ident)
            if obsolete_commitments:
                with self.db.connection:
                    self.db.connection.execute("UPDATE central_outbox SET status='cancelled' WHERE id=?", (row['id'],))
                    for ident in obsolete_commitments:
                        self.db.connection.execute("DELETE FROM central_handled WHERE account_id=? AND event_id=? AND status='reserved'", (self.account_id, ident))
                results.append({'id': row['id'], 'status': 'cancelled', 'reason': 'commitment_cancelled'})
                continue
            savings_ids = [ident for ident in event_ids if ident.startswith('savings:proposal:')]
            if savings_ids and savings_ids[0].rsplit(':', 1)[-1] != now.date().strftime('%G-W%V'):
                with self.db.connection:
                    self.db.connection.execute("UPDATE central_outbox SET status='cancelled' WHERE id=?", (row['id'],))
                    self.db.connection.execute("UPDATE savings_proposals SET status='expired' WHERE account_id=? AND week=?",
                                               (self.account_id, savings_ids[0].rsplit(':', 1)[-1]))
                results.append({'id': row['id'], 'status': 'cancelled', 'reason': 'savings_proposal_expired'})
                continue
            obsolete = self._obsolete_document_events(event_ids, now.date())
            if obsolete:
                # The outbox stores one combined message; requeue valid items for a fresh decision.
                with self.db.connection:
                    for ident in event_ids:
                        self.db.connection.execute(
                            "DELETE FROM central_handled WHERE account_id=? AND event_id=? AND status='reserved'",
                            (self.account_id, ident),
                        )
                    for ident in reminder_ids:
                        self.db.connection.execute(
                            "DELETE FROM central_handled WHERE account_id=? AND event_id=? AND status='reserved'",
                            (self.account_id, 'reminder:' + ident),
                        )
                    self.db.connection.execute(
                        "UPDATE central_outbox SET status='cancelled', next_attempt_at=NULL WHERE id=?",
                        (row['id'],),
                    )
                reason = next(
                    (value for value in ('document_paid', 'deadline_passed', 'document_changed')
                     if value in obsolete.values()),
                    'document_changed',
                )
                results.append({
                    'id': row['id'],
                    'status': 'cancelled',
                    'reason': reason,
                    'suppressed_event_ids': list(obsolete),
                    'requeued_event_ids': [ident for ident in event_ids if ident not in obsolete],
                    'requeued_reminder_ids': reminder_ids,
                })
                continue
            if row['base_message'] is not None and reminder_ids:
                # The user may cancel or reschedule a reminder after reservation.
                from zoneinfo import ZoneInfo
                local_now = now.astimezone(ZoneInfo('Europe/Rome')).replace(tzinfo=None)
                due = {item['reminder_id']: item for item in self.store.due(local_now)}
                reminders = [due[ident] for ident in reminder_ids if ident in due]
                remaining_ids = [item['reminder_id'] for item in reminders]
                removed = set(reminder_ids) - set(remaining_ids)
                event_ids = [ident for ident in event_ids if not (ident.startswith('reminder:') and ident[len('reminder:'):] in removed)]
                parts = [row['base_message']] if row['base_message'] else []
                if reminders:
                    parts.append('Financial reminders:\n' + '\n'.join('- ' + item['description'] + ' (' + item['due_at'].replace('T', ' ') + ')' for item in reminders))
                message = '\n\n'.join(parts)
                with self.db.connection:
                    for ident in removed:
                        self.db.connection.execute("DELETE FROM central_handled WHERE account_id=? AND event_id=? AND status='reserved'", (self.account_id, 'reminder:' + ident))
                    self.db.connection.execute('UPDATE central_outbox SET message=?,event_ids=?,reminder_ids=?,status=? WHERE id=?',
                        (message, json.dumps(event_ids), json.dumps(remaining_ids), row['status'] if message else 'cancelled', row['id']))
                reminder_ids = remaining_ids
                if not message:
                    results.append({'id': row['id'], 'status': 'cancelled'})
                    continue
            with self.db.connection:
                self.db.connection.execute("UPDATE central_outbox SET status='in_flight',attempts=attempts+1,next_attempt_at=?,possibly_sent=CASE WHEN status='in_flight' THEN 1 ELSE possibly_sent END WHERE id=?", ((utc + timedelta(seconds=120)).isoformat(), row['id']))
            try:
                await send(message)
            except Exception as exc:
                status = 'uncertain'
                with self.db.connection:
                    self.db.connection.execute('UPDATE central_outbox SET status=?,next_attempt_at=?,possibly_sent=1 WHERE id=?', (status, (utc + timedelta(seconds=30)).isoformat(), row['id']))
                results.append({'id': row['id'], 'status': status, 'error': type(exc).__name__})
                continue
            with self.db.connection:
                self.db.connection.execute("UPDATE central_outbox SET status='sent',next_attempt_at=NULL WHERE id=?", (row['id'],))
                for ident in event_ids:
                    self.db.connection.execute("UPDATE central_handled SET status='sent' WHERE account_id=? AND event_id=?", (self.account_id, ident))
                    if ident.startswith('commitment:'):
                        _, commitment_id, occurrence = ident.split(':', 2)
                        self.commitments.complete(commitment_id, occurrence)
                    elif ident.startswith('reminder:'):
                        self.db.connection.execute("UPDATE autonomy_reminders SET status='sent' WHERE account_id=? AND reminder_id=?", (self.account_id, ident[len('reminder:'):]))
                    if ident.startswith('savings:proposal:'):
                        self.db.connection.execute("UPDATE savings_proposals SET status='offered' WHERE account_id=? AND week=? AND status='queued'",
                                                   (self.account_id, ident.rsplit(':', 1)[-1]))
                for ident in reminder_ids:
                    self.db.connection.execute("UPDATE autonomy_reminders SET status='sent' WHERE account_id=? AND reminder_id=?", (self.account_id, ident))
            results.append({'id': row['id'], 'status': 'sent'})
        return results


class CentralScheduler:
    """Schedule bank refresh separately from model wakes."""
    def __init__(self, session, account_id, config, bot, chat_id, *, clock=None, decider=None, resumed=False):
        from penny.proactive.decision import ProactiveDecision
        self.session, self.account_id, self.config = session, account_id, config
        self.bot, self.chat_id, self.resumed = bot, chat_id, resumed
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.decider = decider or ProactiveDecision(config['model'])

    async def sync(self, db, now):
        from penny.bank.client import connect_bank
        from penny.bank.sync import sync_transactions
        from revoloot.store import MockBankStore
        store = Autonomy(db, self.account_id)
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
        from zoneinfo import ZoneInfo
        from penny.proactive.memory import wake_times
        from penny.storage.db import PennyDB
        from penny.core.wizard import Wizard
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
