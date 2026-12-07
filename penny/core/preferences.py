"""Independent proactive preferences and conversational configuration."""
from datetime import date, timedelta
import json

from penny.core.wizard import cents
from penny.finance.budgets import propose_budget
from penny.finance.calculations import group_expenses_by_category


FEATURES = ("report", "budget", "documents")
MENU = ("Penny commands:\n/balance or /saldo - account balance\n/report - periodic reports\n"
        "/budget - budget alerts\n/documents - document deadline alerts\n/menu or /help - this menu\n/start - start Penny")
COMMANDS = frozenset(('/start', '/help', '/balance', '/saldo', '/menu', '/report', '/budget', '/documents'))


def unknown_command(text):
    words = text.strip().split(maxsplit=1)
    if not words:
        return False
    command = words[0].split('@', 1)[0].lower()
    return command.startswith('/') and command not in COMMANDS


def unknown_command_message():
    return "Command not recognized. Here are the available commands:\n\n" + MENU
FIXED_PROMPT = ("Enter fixed monthly expenses as category=EUR pairs, for example housing=500,utilities=100, or none. "
                "Categories: housing, utilities, groceries, transport, health, subscriptions, leisure, shopping, other.")


class Preferences:
    def __init__(self, db, account_id):
        self.db, self.account_id = db, account_id
        self.profile_id = db.get_account_info(account_id)["profile_id"]
        db.connection.executescript("""
            CREATE TABLE IF NOT EXISTS proactive_preferences (
                account_id TEXT NOT NULL, feature TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 0, weekly_limit INTEGER,
                frequency_days INTEGER NOT NULL DEFAULT 7,
                warning_pct INTEGER NOT NULL DEFAULT 80,
                critical_pct INTEGER NOT NULL DEFAULT 100,
                PRIMARY KEY(account_id, feature));
            CREATE TABLE IF NOT EXISTS proactive_wizard (
                account_id TEXT PRIMARY KEY, feature TEXT NOT NULL,
                step TEXT NOT NULL, draft TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS proactive_migrations (account_id TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS recurring_budget_versions (
                profile_id TEXT NOT NULL, effective_month TEXT NOT NULL,
                allocations TEXT NOT NULL, PRIMARY KEY(profile_id, effective_month));
        """)
        with db.connection:
            if not db.connection.execute("SELECT 1 FROM proactive_migrations WHERE account_id=?", (account_id,)).fetchone():
                tables = {r[0] for r in db.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if "checkin_settings" in tables:
                    db.connection.execute("DELETE FROM checkin_settings WHERE account_id=?", (account_id,))
                if "proactive_outbox" in tables:
                    db.connection.execute("UPDATE proactive_outbox SET status='cancelled' WHERE account_id=? AND feature='financial_checkin' AND status IN ('pending','retry','in_flight')", (account_id,))
                if "proactive_schedule" in tables:
                    db.connection.execute("DELETE FROM proactive_schedule WHERE account_id=?", (account_id,))
                db.connection.execute("INSERT INTO proactive_migrations VALUES (?)", (account_id,))

    def state(self, feature):
        if feature not in FEATURES:
            raise ValueError("Unknown proactive category")
        row = self.db.connection.execute("SELECT * FROM proactive_preferences WHERE account_id=? AND feature=?", (self.account_id, feature)).fetchone()
        return dict(row) if row else dict(account_id=self.account_id, feature=feature, enabled=0, weekly_limit=None, frequency_days=7, warning_pct=80, critical_pct=100)

    def set_state(self, feature, **changes):
        state = self.state(feature)
        state.update(changes)
        if state['enabled'] not in (0, 1, False, True) or (state['weekly_limit'] is not None and not 1 <= int(state['weekly_limit']) <= 10000):
            raise ValueError('Invalid notification settings')
        if state['enabled'] and state['weekly_limit'] is None:
            raise ValueError('An enabled category requires a weekly limit')
        if not 1 <= int(state['frequency_days']) <= 365 or not 0 < int(state['warning_pct']) < int(state['critical_pct']) <= 100:
            raise ValueError('Invalid frequency or thresholds')
        self.db.connection.execute("""INSERT INTO proactive_preferences VALUES (:account_id,:feature,:enabled,:weekly_limit,:frequency_days,:warning_pct,:critical_pct)
            ON CONFLICT(account_id,feature) DO UPDATE SET enabled=excluded.enabled,weekly_limit=excluded.weekly_limit,
            frequency_days=excluded.frequency_days,warning_pct=excluded.warning_pct,critical_pct=excluded.critical_pct""", state)

    def save_budget(self, month, allocations):
        self.db.connection.execute("INSERT INTO recurring_budget_versions VALUES (?,?,?) ON CONFLICT(profile_id,effective_month) DO UPDATE SET allocations=excluded.allocations", (self.profile_id, month, json.dumps(allocations)))

    def draft(self):
        row = self.db.connection.execute("SELECT * FROM proactive_wizard WHERE account_id=?", (self.account_id,)).fetchone()
        if not row:
            return None
        return {**dict(row), "draft": json.loads(row['draft'])}

    def put_draft(self, feature, step, draft):
        with self.db.connection:
            self.db.connection.execute("INSERT OR REPLACE INTO proactive_wizard VALUES (?,?,?,?)", (self.account_id, feature, step, json.dumps(draft)))

    def clear_draft(self):
        with self.db.connection:
            self.db.connection.execute("DELETE FROM proactive_wizard WHERE account_id=?", (self.account_id,))

    def handles(self, text):
        return text.strip().lower() in ('/report', '/budget', '/documents', '/menu') or unknown_command(text) or (not text.startswith('/') and self.draft() is not None)

    def handle(self, text, day=None):
        day = day or date.today()
        text = text.strip().lower()
        if unknown_command(text):
            return unknown_command_message()
        if text == '/menu':
            self.clear_draft()
            return MENU
        if text in ('/report', '/budget', '/documents'):
            feature = text[1:]
            self.put_draft(feature, 'menu', {})
            state = self.state(feature)
            return f"{feature.title()} is {'enabled' if state['enabled'] else 'paused'}; weekly limit: {state['weekly_limit'] or 'not set'}. Choose configure, enable, pause, or cancel."
        current = self.draft()
        if not current:
            return None
        feature, step, draft = current['feature'], current['step'], current['draft']
        if text == 'cancel':
            self.clear_draft()
            return 'Configuration cancelled.'
        if step == 'menu':
            if text == 'pause':
                with self.db.connection:
                    self.set_state(feature, enabled=0)
                self.clear_draft()
                return f'{feature.title()} paused.'
            if text == 'enable' and self.state(feature)['weekly_limit']:
                with self.db.connection:
                    self.set_state(feature, enabled=1)
                self.clear_draft()
                return f'{feature.title()} enabled.'
            if text not in ('configure', 'enable'):
                return 'Choose configure, enable, pause, or cancel.'
            if feature in ('report', 'documents'):
                self.put_draft(feature, 'frequency', {})
                return ('Days before a document deadline to check (1-365), or default for 7:' if feature == 'documents'
                        else 'Report period in days (1-365), or default for 7:')
            profile = self.db.connection.execute('SELECT expected_monthly_income_cents FROM profiles WHERE profile_id=?', (self.profile_id,)).fetchone()
            draft['income'] = profile[0] if profile else None
            if draft['income'] is None:
                self.put_draft(feature, 'income', draft)
                return 'Monthly income in EUR:'
            self.put_draft(feature, 'fixed', draft)
            return FIXED_PROMPT
        try:
            if step == 'frequency':
                value = 7 if text == 'default' else int(text)
                if not 1 <= value <= 365: raise ValueError()
                draft['frequency_days'] = value
                self.put_draft(feature, 'limit', draft)
                return f'Maximum {feature} messages per week (1-10000):'
            if step == 'income':
                draft['income'] = cents(text)
                if draft['income'] < 0: raise ValueError()
                self.put_draft(feature, 'fixed', draft)
                return FIXED_PROMPT
            if step == 'fixed':
                fixed = self.parse_allocations(text, allow_none=True)
                start = (day - timedelta(days=90)).isoformat()
                rows = self.db.get_transactions(self.account_id, start, (day + timedelta(days=1)).isoformat())
                history = group_expenses_by_category(rows, start, (day + timedelta(days=1)).isoformat())
                proposal = propose_budget(draft['income'], history, fixed)
                draft['allocations'] = proposal['allocations']
                draft['feasible'] = proposal['feasible']
                self.put_draft(feature, 'proposal', draft)
                return self.proposal_text(draft)
            if step == 'proposal':
                if text == 'confirm':
                    if not draft['allocations'] or not draft['feasible']:
                        return 'Provide a non-empty affordable allocation before confirming. Enter category=EUR pairs.'
                    self.put_draft(feature, 'thresholds', draft)
                    return 'Warning and critical percentages as 80,100, or default:'
                draft['allocations'] = self.parse_allocations(text)
                draft['feasible'] = sum(draft['allocations'].values()) <= draft['income']
                self.put_draft(feature, 'proposal', draft)
                return self.proposal_text(draft)
            if step == 'thresholds':
                warning, critical = (80, 100) if text == 'default' else map(int, text.split(','))
                if not 0 < warning < critical <= 100: raise ValueError()
                draft.update(warning_pct=warning, critical_pct=critical)
                self.put_draft(feature, 'limit', draft)
                return 'Maximum budget messages per week (1-10000):'
            if step == 'limit':
                limit = int(text)
                if not 1 <= limit <= 10000: raise ValueError()
                with self.db.connection:
                    if feature == 'budget':
                        self.save_budget(day.strftime('%Y-%m'), draft['allocations'])
                        self.db.connection.execute('UPDATE profiles SET expected_monthly_income_cents=? WHERE profile_id=? AND expected_monthly_income_cents IS NULL', (draft['income'], self.profile_id))
                        self.set_state(feature, enabled=1, weekly_limit=limit, warning_pct=draft['warning_pct'], critical_pct=draft['critical_pct'])
                    else:
                        self.set_state(feature, enabled=1, weekly_limit=limit, frequency_days=draft['frequency_days'])
                self.clear_draft()
                return f'{feature.title()} configured and enabled; maximum {limit} messages per week.'
        except (ValueError, TypeError):
            return 'Invalid input. Please follow the requested format, or enter cancel.'
        return 'Configuration unavailable. Enter cancel and try again.'

    def parse_allocations(self, text, allow_none=False):
        if allow_none and text == 'none': return {}
        valid = {row[0] for row in self.db.connection.execute("SELECT category FROM categories WHERE type='expense'")}
        result = {}
        for pair in text.split(','):
            category, value = pair.split('=', 1)
            category = category.strip()
            if category not in valid or category in result: raise ValueError()
            amount = cents(value.strip())
            if amount < 0: raise ValueError()
            result[category] = amount
        if not result: raise ValueError()
        return result

    @staticmethod
    def proposal_text(draft):
        amounts = ', '.join(f'{key}={value // 100}.{value % 100:02d} EUR' for key, value in sorted(draft['allocations'].items())) or 'none'
        return f"Proposed monthly allocation: {amounts}. {'Within income.' if draft['feasible'] else 'Exceeds income.'} Enter confirm or replace it with category=EUR pairs."


class SimulationCategory:
    """Use the shared category settings with simulation's recorded deliveries."""
    def __init__(self, preferences, feature):
        self.preferences, self.feature = preferences, feature
        self.db, self.account_id = preferences.db, preferences.account_id
        self.db.connection.execute("""CREATE TABLE IF NOT EXISTS checkin_sent (
            account_id TEXT NOT NULL, feature TEXT NOT NULL, event_id TEXT NOT NULL,
            sent_date TEXT NOT NULL, PRIMARY KEY(account_id,feature,event_id))""")

    def eligibility(self, day, event_id):
        state = self.preferences.state(self.feature)
        if not state['enabled'] or not state['weekly_limit']: return 'disabled'
        args = (self.account_id, self.feature, event_id)
        if self.db.connection.execute('SELECT 1 FROM checkin_sent WHERE account_id=? AND feature=? AND event_id=?', args).fetchone(): return 'duplicate'
        start = day - timedelta(days=day.weekday())
        count = self.db.connection.execute('SELECT COUNT(*) FROM checkin_sent WHERE account_id=? AND feature=? AND sent_date>=? AND sent_date<?', (self.account_id, self.feature, start.isoformat(), (start + timedelta(days=7)).isoformat())).fetchone()[0]
        return 'limit_reached' if count >= state['weekly_limit'] else 'eligible'

    async def record(self, day, event_id, message, deliver=None):
        if self.eligibility(day, event_id) != 'eligible': return False
        if deliver is not None: await deliver(message)
        with self.db.connection:
            self.db.connection.execute('INSERT INTO checkin_sent VALUES (?,?,?,?)', (self.account_id, self.feature, event_id, day.isoformat()))
        return True
