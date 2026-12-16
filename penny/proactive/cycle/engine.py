"""Prepare proactive decisions and enqueue approved messages."""
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4
import asyncio
from datetime import time

from penny.proactive.memory import Autonomy
from penny.proactive.cycle.decision import CheckContext, get_providers, normalize_candidate


from penny.proactive.delivery.outbox import DeliveryMixin


class CentralProactive(DeliveryMixin):
    def __init__(self, db, account_id, database, decider, providers=None):
        # Inject the decider and providers so tests can run without a real LLM.
        self.db, self.account_id, self.database = db, account_id, database
        self.decider = decider
        self.providers = tuple(get_providers() if providers is None else providers)
        self.store = Autonomy(db, account_id)
        from penny.core.dialogs.savings import Savings
        self.savings = Savings(db, account_id)
        from penny.proactive.commitments.store import Commitments
        # Persist queued messages, handled identities and reviewed budget thresholds in SQLite.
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
        # Migrate an older queue schema without rebuilding existing data.
        columns = {row[1] for row in db.connection.execute('PRAGMA table_info(central_outbox)')}
        if 'base_message' not in columns:
            db.connection.execute('ALTER TABLE central_outbox ADD COLUMN base_message TEXT')
            db.connection.commit()

    def known(self, event_id):
        # Use durable account-scoped identities, not an in-memory list, across wakes and restarts.
        if self.db.connection.execute(
            'SELECT 1 FROM central_handled WHERE account_id=? AND event_id=?',
            (self.account_id, event_id),
        ).fetchone():
            return True

        # Support legacy document IDs when checking the newer milestone-based identities.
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
            # Map an earlier daily notification to its corresponding 1-, 3- or 7-day stage.
            legacy_stage = next(
                (stage for stage in (1, 3, 7) if days_until_due <= stage),
                None,
            )
            if legacy_stage == stage_days:
                return True
        return False

    async def wake(self, now, stale=False, last_sync=None, manual_candidates=()):
        # One wake returns its decision and records anything queued for delivery.
        settings = self.store.state()
        if not settings['enabled']:
            return {'status': 'paused'}
        # Explicit user commitments have priority over autonomous observations.
        from penny.finance.repository import FinancialRepository
        budget = FinancialRepository(self.db, self.account_id).financial_check(now.date().isoformat())['budget_status']
        # Find due confirmed commitments and remove occurrences already reserved or handled.
        due = [item for item in self.commitments.due(now, budget) if not self.known(item['event_id'])]
        for reminder in self.store.due(now):
            ident = 'reminder:' + reminder['reminder_id']
            if not self.known(ident):
                due.insert(0, {'kind': 'reminder', 'event_id': ident, 'occurrence': reminder['due_at'],
                            'payload': {'description': reminder['description']}})
        # Handle reminders first, then order other due commitments by occurrence.
        due.sort(key=lambda item: (0 if item['kind'] == 'reminder' else 1, item['occurrence']))
        if due:
            # Process one commitment per wake; preparation can fail without losing the commitment.
            item = due[0]
            try:
                prepared = await self.decider.prepare_commitment(item, self.db, self.account_id, now.date(), stale, last_sync)
            except Exception as exc:
                prepared = {'status': 'error', 'reason': type(exc).__name__}
            outbox_id = None
            # Only verified ready messages may enter the persistent queue.
            if prepared.get('status') == 'ready' and prepared.get('message'):
                outbox_id = uuid4().hex
                # Reserve the event and enqueue its message in the same transaction.
                with self.db.connection:
                    existing = self.db.connection.execute('SELECT 1 FROM central_handled WHERE account_id=? AND event_id=?',
                                                          (self.account_id, item['event_id'])).fetchone()
                    if not existing:
                        self.db.connection.execute('INSERT INTO central_outbox(id,account_id,message,event_ids,reminder_ids,status,base_message) VALUES (?,?,?,?,?,?,?)',
                            (outbox_id, self.account_id, prepared['message'], json.dumps([item['event_id']]), '[]', 'pending', prepared['message']))
                        self.db.connection.execute("INSERT INTO central_handled VALUES (?,?,'reserved')", (self.account_id, item['event_id']))
                    else:
                        outbox_id = None
            # Record the decision for evaluation; actual sending is handled separately by the outbox.
            result = {'status': 'checked', 'decision': prepared.get('status'), 'reason': prepared.get('reason', 'commitment'),
                      'candidates': [], 'candidate_ids': [], 'selected_ids': [item['event_id']] if outbox_id else [],
                      'selected': item['event_id'] if outbox_id else None, 'outbox_id': outbox_id,
                      'reminders': [], 'errors': [], 'commitment': item['event_id'],
                      'checks': prepared.get('checks', [])}
            self.store.record(now, result)
            return result
        # With no due commitment, collect candidates from the registered providers.
        context = CheckContext(self.account_id, now.date(), self.database, stale, last_sync, stale)
        candidates, errors = [], []
        # A failing provider must not prevent other providers from producing candidates.
        for provider in self.providers:
            try:
                candidates.extend(await provider.collect(context))
            except Exception as exc:
                errors.append(f'{type(provider).__name__}: {type(exc).__name__}')
        candidates.extend(manual_candidates)
        items = []
        for value in candidates:
            try:
                # Normalize provider identities by source to avoid collisions between unrelated events.
                item = normalize_candidate(value, allow_legacy=True)
                if item.get('source') == 'documents':
                    # Preserve stable milestone IDs; maintain the daily suffix only for legacy document IDs.
                    if not item['event_id'].rsplit(':', 1)[-1].startswith('stage-'):
                        item['event_id'] += ':' + now.date().isoformat()
                if item.get('feature') == 'budget' and type(item['facts'].get('spent_cents')) is int:
                    # Do not reconsider a declined budget event on the same day or at unchanged spending.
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
            # With the real decider, a wake can also discover observations through tools.
            try:
                from penny.proactive.cycle.decision import ProactiveDecision
                if isinstance(self.decider, ProactiveDecision):
                    from penny.agent.tools.finance_tools import finance_tools
                    from penny.agent.tools.bank_tools import bank_tools
                    from penny.agent.tools.document_tools import document_tools
                    from penny.agent.tools.skills_tools import read_skill
                    from penny.core.dialogs.preferences import Preferences
                    budget = Preferences(self.db, self.account_id).state('budget')['enabled']
                    # Give the model recent checks and messages to help avoid repeats.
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
                    # Bind financial tools to the wake date; remove budget access if monitoring is disabled.
                    clock = {'date': now.date()}
                    recent = [tool for tool in bank_tools(self.db, None, self.account_id, clock)
                              if tool.name == 'get_recent_transactions']
                    self.decider.wake_tools = finance_tools(self.db, None, self.account_id, clock) + recent + document_tools(self.db, self.account_id, clock) + [read_skill]
                    if not budget:
                        self.decider.wake_tools = [t for t in self.decider.wake_tools if t.name != 'get_budget_status']
                # Support real model decisions and injected test deciders through the same interface.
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
        # Accept only selected identities that actually exist in this wake.
        selected_ids = decision.get('event_ids') or ([decision.get('event_id')] if decision.get('event_id') else []) if decision.get('status') == 'ready' else []
        if not isinstance(selected_ids, list) or any(ident not in {item['event_id'] for item in items} for ident in selected_ids):
            selected_ids = []
        # A ready decision also needs non-empty message text to reserve its identities.
        text = decision.get('message', '').strip() if selected_ids and isinstance(decision.get('message'), str) else ''
        if not text:
            selected_ids = []
        savings_proposal = None
        # Savings ideas are optional and limited to one proposal per ISO calendar week.
        week = now.date().strftime('%G-W%V')
        enabled = self.db.connection.execute('SELECT enabled FROM savings_settings WHERE account_id=?', (self.account_id,)).fetchone()
        already = self.db.connection.execute('SELECT 1 FROM savings_proposals WHERE account_id=? AND week=?', (self.account_id, week)).fetchone()
        if (not text and not reminders and not stale and enabled and enabled[0] and not already
                and self.savings.draft() is None and hasattr(self.decider, 'suggest_savings')):
            try:
                amount = await self.decider.suggest_savings(self.db, self.account_id, now.date())
                # Validate the proposed amount before offering it; no bank transfer is performed here.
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
        # Reserve selected identities in the same transaction as the queue entry.
        with self.db.connection:
            # Record unselected budget candidates only after a completed model decision.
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
            # No selected message means no queue entry or reserved event identity.
            if parts:
                outbox_id = uuid4().hex
                self.db.connection.execute('INSERT INTO central_outbox(id,account_id,message,event_ids,reminder_ids,status,base_message) VALUES (?,?,?,?,?,?,?)',
                    (outbox_id, self.account_id, '\n\n'.join(parts), json.dumps(ids), json.dumps([r['reminder_id'] for r in reminders]), 'pending', text))
                for ident in ids:
                    self.db.connection.execute("INSERT OR IGNORE INTO central_handled VALUES (?,?,'reserved')", (self.account_id, ident))
            else:
                outbox_id = None
        # Expose candidates, decisions, selected IDs and diagnostics for simulation evaluation.
        result = {'status': 'checked', 'candidates': items, 'candidate_ids': [i['event_id'] for i in items], 'decision': decision.get('status'),
                  'selected': selected_ids[0] if selected_ids else None, 'selected_ids': selected_ids, 'reminders': [r['reminder_id'] for r in reminders], 'outbox_id': outbox_id, 'errors': errors}
        result.update({k: decision[k] for k in ('reason', 'tool_trace', 'checks', 'selected_facts', 'discovery_summary', 'selection_diagnostics') if k in decision})
        self.store.record(now, result)
        return result

