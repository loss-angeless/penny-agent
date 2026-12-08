"""Shared persistent settings, reminders and wake schedule."""
from datetime import date, datetime, time
import json
from pathlib import Path
from uuid import uuid4


def wake_times(count):
    if type(count) is not int or not 1 <= count <= 5:
        raise ValueError('Wake count must be between 1 and 5')
    if count == 1:
        return [time(15, 0)]
    return [time((540 + 720 * i // (count - 1)) // 60,
                 (540 + 720 * i // (count - 1)) % 60) for i in range(count)]


class Autonomy:
    def __init__(self, db, account_id):
        self.db, self.account_id = db, account_id
        db.connection.executescript('''
            CREATE TABLE IF NOT EXISTS autonomy_settings (
                account_id TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1,
                wakes_per_day INTEGER NOT NULL DEFAULT 3,
                report_days INTEGER NOT NULL DEFAULT 7, wizard_step TEXT,
                last_wake TEXT, last_sync_day TEXT,
                response_preference TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS autonomy_reminders (
                reminder_id TEXT PRIMARY KEY, account_id TEXT NOT NULL,
                description TEXT NOT NULL, due_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
            );
            CREATE TABLE IF NOT EXISTS autonomy_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL,
                occurred_at TEXT NOT NULL, details TEXT NOT NULL
            );
        ''')
        with db.connection:
            db.connection.execute('INSERT OR IGNORE INTO autonomy_settings(account_id) VALUES (?)', (account_id,))

    def state(self):
        return dict(self.db.connection.execute('SELECT * FROM autonomy_settings WHERE account_id=?', (self.account_id,)).fetchone())

    def update(self, **values):
        allowed = {'enabled', 'wakes_per_day', 'report_days', 'wizard_step', 'last_wake', 'last_sync_day', 'response_preference'}
        if not values or not set(values) <= allowed:
            raise ValueError('Invalid autonomy setting')
        with self.db.connection:
            self.db.connection.execute('UPDATE autonomy_settings SET ' + ','.join(k + '=?' for k in values) + ' WHERE account_id=?', (*values.values(), self.account_id))
        if 'response_preference' in values:
            db_path = self.db.connection.execute('PRAGMA database_list').fetchone()[2]
            if db_path:
                path = Path(db_path).parent / 'preferences.md'
                temp = path.with_suffix('.tmp')
                temp.write_text('# Response preference\n\n' + values['response_preference'] + '\n', encoding='utf-8')
                temp.replace(path)

    def handle(self, text):
        text = text.strip().lower()
        state = self.state()
        if text == '/proactive':
            self.update(wizard_step='menu')
            return (f"Proactivity: {'active' if state['enabled'] else 'paused'}, {state['wakes_per_day']} wakes/day, "
                    f"report every {state['report_days']} days. Choose wakes, report, pause, enable or cancel.")
        if not state['wizard_step']:
            return None
        if text == 'cancel':
            self.update(wizard_step=None)
            return 'Proactivity settings closed.'
        if state['wizard_step'] == 'menu':
            if text in ('pause', 'enable'):
                self.update(enabled=int(text == 'enable'), wizard_step=None)
                return 'Proactivity ' + ('enabled.' if text == 'enable' else 'paused.')
            if text in ('wakes', 'report'):
                self.update(wizard_step=text)
                return 'Enter wakes per day (1-5):' if text == 'wakes' else 'Enter report period in days (1-365):'
            return 'Choose wakes, report, pause, enable or cancel.'
        try:
            value = int(text)
            if state['wizard_step'] == 'wakes' and 1 <= value <= 5:
                self.update(wakes_per_day=value, wizard_step=None)
                return f'Wake frequency saved: {value} per day.'
            if state['wizard_step'] == 'report' and 1 <= value <= 365:
                self.update(report_days=value, wizard_step=None)
                return f'Report period saved: {value} days.'
        except ValueError:
            pass
        return 'Invalid number. Enter a value in the requested range or cancel.'

    def add_reminder(self, description, due_at):
        description = description.strip()
        if not description or len(description) > 500:
            raise ValueError('Provide a short reminder description')
        try:
            parsed = datetime.fromisoformat(due_at)
        except ValueError:
            parsed = datetime.combine(date.fromisoformat(due_at), time.min)
        if parsed.tzinfo is not None:
            raise ValueError('Use a local Rome date and time without timezone')
        ident = uuid4().hex
        with self.db.connection:
            self.db.connection.execute('INSERT INTO autonomy_reminders VALUES (?,?,?,?,?)', (ident, self.account_id, description, parsed.isoformat(), 'pending'))
        return {'id': ident, 'description': description, 'due_at': parsed.isoformat(), 'status': 'pending'}

    def reminders(self):
        return [dict(row) for row in self.db.connection.execute("SELECT reminder_id,description,due_at,status FROM autonomy_reminders WHERE account_id=? AND status='pending' ORDER BY due_at", (self.account_id,))]

    def cancel_reminder(self, ident):
        with self.db.connection:
            result = self.db.connection.execute("UPDATE autonomy_reminders SET status='cancelled' WHERE account_id=? AND reminder_id=? AND status='pending'", (self.account_id, ident))
        return bool(result.rowcount)

    def due(self, now):
        return [row for row in self.reminders() if datetime.fromisoformat(row['due_at']) <= now.replace(tzinfo=None)]

    def history(self):
        rows = self.db.connection.execute('SELECT occurred_at,details FROM autonomy_history WHERE account_id=? ORDER BY id DESC LIMIT 15', (self.account_id,)).fetchall()
        return [{'occurred_at': row[0], 'details': json.loads(row[1])} for row in rows]

    def record(self, now, details):
        with self.db.connection:
            self.db.connection.execute('INSERT INTO autonomy_history(account_id,occurred_at,details) VALUES (?,?,?)', (self.account_id, now.isoformat(), json.dumps(details, ensure_ascii=False)))
            self.db.connection.execute('UPDATE autonomy_settings SET last_wake=? WHERE account_id=?', (now.isoformat(), self.account_id))
