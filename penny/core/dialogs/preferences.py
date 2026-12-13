"""Budget settings and conversational configuration."""
from datetime import date, timedelta
import json

from penny.core.dialogs.wizard import cents
from penny.finance.budgets.budgets import propose_budget
from penny.finance.calculations import group_expenses_by_category


FEATURES = ("report", "budget", "documents")
MENU = ("Penny commands:\n"
        "/start - begin or continue initial setup\n"
        "/balance - show your bank account balance\n"
        "/budget - configure budgets and optional threshold suggestions\n"
        "/savings - view your savings pot or transfer funds\n"
        "/commitments - list, edit or cancel confirmed requests\n"
        "/income - update your monthly reference income\n"
        "/proactive - configure wake frequency and pause\n"
        "/menu - show the available commands\n"
        "/help - explain the available commands")
COMMANDS = frozenset(('/start', '/help', '/balance', '/menu', '/budget', '/income', '/proactive', '/savings', '/commitments'))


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
                enabled INTEGER NOT NULL DEFAULT 0,
                warning_pct INTEGER NOT NULL DEFAULT 80,
                critical_pct INTEGER NOT NULL DEFAULT 100,
                PRIMARY KEY(account_id, feature));
            CREATE TABLE IF NOT EXISTS proactive_wizard (
                account_id TEXT PRIMARY KEY, feature TEXT NOT NULL,
                step TEXT NOT NULL, draft TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS recurring_budget_versions (
                profile_id TEXT NOT NULL, effective_month TEXT NOT NULL,
                allocations TEXT NOT NULL, PRIMARY KEY(profile_id, effective_month));
        """)

    def state(self, feature):
        if feature not in FEATURES:
            raise ValueError("Unknown proactive category")
        row = self.db.connection.execute("SELECT * FROM proactive_preferences WHERE account_id=? AND feature=?", (self.account_id, feature)).fetchone()
        return ({key: row[key] for key in ('account_id', 'feature', 'enabled', 'warning_pct', 'critical_pct')}
                if row else dict(account_id=self.account_id, feature=feature, enabled=0, warning_pct=80, critical_pct=100))

    def set_state(self, feature, **changes):
        state = self.state(feature)
        if not set(changes) <= {'enabled', 'warning_pct', 'critical_pct'}:
            raise ValueError('Invalid notification settings')
        state.update(changes)
        if state['enabled'] not in (0, 1, False, True):
            raise ValueError('Invalid notification settings')
        if not 0 < int(state['warning_pct']) < int(state['critical_pct']) <= 100:
            raise ValueError('Invalid thresholds')
        self.db.connection.execute("""INSERT INTO proactive_preferences(account_id,feature,enabled,warning_pct,critical_pct)
            VALUES (:account_id,:feature,:enabled,:warning_pct,:critical_pct)
            ON CONFLICT(account_id,feature) DO UPDATE SET enabled=excluded.enabled,
            warning_pct=excluded.warning_pct,critical_pct=excluded.critical_pct""", state)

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
        from penny.proactive.memory import Autonomy
        return text.strip().lower() in ('/proactive', '/income', '/budget', '/menu') or unknown_command(text) or (not text.startswith('/') and (self.draft() is not None or Autonomy(self.db, self.account_id).state()['wizard_step'] is not None))

    def handle(self, text, day=None):
        day = day or date.today()
        text = text.strip().lower()
        if unknown_command(text):
            return unknown_command_message()
        from penny.proactive.memory import Autonomy
        autonomy = Autonomy(self.db, self.account_id)
        if text == '/income':
            self.clear_draft()
            autonomy.update(wizard_step='income')
            return 'Enter your new monthly reference income in EUR, or cancel:'
        if not text.startswith('/') and autonomy.state()['wizard_step'] == 'income':
            if text == 'cancel':
                autonomy.update(wizard_step=None)
                return 'Income update cancelled.'
            try:
                amount = cents(text)
                if amount < 0: raise ValueError()
                with self.db.connection:
                    self.db.connection.execute('UPDATE profiles SET expected_monthly_income_cents=? WHERE profile_id=?', (amount, self.profile_id))
                autonomy.update(wizard_step=None)
                return 'Monthly reference income updated; approved budgets remain unchanged.'
            except ValueError:
                return 'Enter a non-negative income in EUR, or cancel.'
        if text == '/proactive' or (not text.startswith('/') and autonomy.state()['wizard_step']):
            if text == '/proactive': self.clear_draft()
            return autonomy.handle(text)
        if text == '/menu':
            self.clear_draft()
            autonomy.update(wizard_step=None)
            return MENU
        if text == '/budget':
            autonomy.update(wizard_step=None)
            self.put_draft('budget', 'menu', {})
            return 'Choose configure to propose or modify your budget, or cancel.'
        current = self.draft()
        if not current:
            return None
        feature, step, draft = current['feature'], current['step'], current['draft']
        if text == 'cancel':
            self.clear_draft()
            return 'Configuration cancelled.'
        if step == 'menu':
            if text != 'configure':
                return 'Choose configure or cancel.'
            profile = self.db.connection.execute('SELECT expected_monthly_income_cents FROM profiles WHERE profile_id=?', (self.profile_id,)).fetchone()
            draft['income'] = profile[0] if profile else None
            if draft['income'] is None:
                self.put_draft(feature, 'income', draft)
                return 'Monthly income in EUR:'
            self.put_draft(feature, 'fixed', draft)
            return FIXED_PROMPT
        try:
            if step == 'income':
                draft['income'] = cents(text)
                if draft['income'] < 0: raise ValueError()
                self.put_draft(feature, 'fixed', draft)
                return FIXED_PROMPT
            if step == 'fixed':
                fixed = self.parse_allocations(text, allow_none=True)
                try:
                    start = day.replace(year=day.year - 1).isoformat()
                except ValueError:  # 29 February
                    start = day.replace(year=day.year - 1, day=28).isoformat()
                rows = self.db.get_transactions(self.account_id, start, (day + timedelta(days=1)).isoformat())
                history = group_expenses_by_category(rows, start, (day + timedelta(days=1)).isoformat())
                proposal = propose_budget(draft['income'], history, fixed)
                categories = [row[0] for row in self.db.connection.execute("SELECT category FROM categories WHERE type='expense' ORDER BY category")]
                draft['allocations'] = {category: proposal['allocations'].get(category, 0) for category in categories}
                draft['feasible'] = proposal['feasible']
                draft['history_incomplete'] = not rows or min(row['posted_at'] for row in rows) > start
                draft['needs_manual'] = not any(value > 0 for value in history.values()) and not fixed
                self.put_draft(feature, 'proposal', draft)
                return self.proposal_text(draft)
            if step == 'proposal':
                if text == 'confirm':
                    if draft.get('needs_manual'):
                        return 'No spending history is available. Enter category=EUR pairs before confirming.'
                    if not draft['allocations'] or not draft['feasible']:
                        return 'Provide a non-empty affordable allocation before confirming. Enter category=EUR pairs.'
                    self.put_draft(feature, 'thresholds', draft)
                    return 'Enter optional warning and critical suggestion percentages as 80,100, or default. Penny may choose whether to notify you:'
                draft['allocations'] = self.parse_allocations(text)
                draft['needs_manual'] = False
                draft['feasible'] = sum(draft['allocations'].values()) <= draft['income']
                self.put_draft(feature, 'proposal', draft)
                return self.proposal_text(draft)
            if step == 'thresholds':
                warning, critical = (80, 100) if text == 'default' else map(int, text.split(','))
                if not 0 < warning < critical <= 100: raise ValueError()
                draft.update(warning_pct=warning, critical_pct=critical)
                with self.db.connection:
                    self.save_budget(day.strftime('%Y-%m'), draft['allocations'])
                    self.db.connection.execute('UPDATE profiles SET expected_monthly_income_cents=? WHERE profile_id=? AND expected_monthly_income_cents IS NULL', (draft['income'], self.profile_id))
                    self.set_state(feature, enabled=1, warning_pct=warning, critical_pct=critical)
                self.clear_draft()
                return 'Budget configured and approved.'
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
        warning = ' Less than 12 months of history are available.' if draft.get('history_incomplete') else ''
        return f"Proposed monthly allocation: {amounts}. {'Within income.' if draft['feasible'] else 'Exceeds income.'}{warning} Enter confirm or replace it with category=EUR pairs."
