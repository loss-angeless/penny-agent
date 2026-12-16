"""Durable, explicitly confirmed user commitments and occurrence identities."""
from datetime import datetime, timedelta
import json
from uuid import uuid4


class Commitments:
    def __init__(self, db, account_id):
        # Store confirmed commitments separately from drafts awaiting user approval.
        self.db, self.account_id = db, account_id
        db.connection.executescript('''
            CREATE TABLE IF NOT EXISTS user_commitments (
                id TEXT PRIMARY KEY, account_id TEXT NOT NULL, kind TEXT NOT NULL,
                payload TEXT NOT NULL, next_due TEXT, status TEXT NOT NULL DEFAULT 'active'
            );
            CREATE TABLE IF NOT EXISTS commitment_drafts (
                account_id TEXT PRIMARY KEY, payload TEXT NOT NULL
            );
        ''')

    def draft(self):
        # Recover a pending user draft from persistent storage.
        row = self.db.connection.execute('SELECT payload FROM commitment_drafts WHERE account_id=?', (self.account_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def put_draft(self, value):
        with self.db.connection:
            self.db.connection.execute('INSERT OR REPLACE INTO commitment_drafts VALUES (?,?)',
                                       (self.account_id, json.dumps(value, ensure_ascii=False)))

    def clear_draft(self):
        with self.db.connection:
            self.db.connection.execute('DELETE FROM commitment_drafts WHERE account_id=?', (self.account_id,))

    def create(self, spec, replace_id=None, ident=None, clear_draft=False):
        # Allow only the supported commitment kinds and validate their payloads.
        kind = spec.get('kind')
        if kind not in ('report', 'threshold', 'reminder'):
            raise ValueError('Unsupported commitment')
        payload = dict(spec)
        due = None
        if kind in ('report', 'reminder'):
            # Scheduled times are stored as local Rome wall-clock times.
            due = datetime.fromisoformat(spec['due_at'])
            if due.tzinfo is not None:
                raise ValueError('Use a local Rome date and time')
            due = due.isoformat()
        if kind == 'report':
            # The report interval and reporting window are independent positive day counts.
            if any(type(spec.get(key)) is not int or not 1 <= spec[key] <= 365 for key in ('interval_days', 'report_days')):
                raise ValueError('Invalid report period or frequency')
        if kind == 'threshold':
            # Only known expense categories and percentages between 1 and 100 are valid.
            valid = {row[0] for row in self.db.connection.execute("SELECT category FROM categories WHERE type='expense'")}
            if spec.get('category') not in valid or type(spec.get('threshold_pct')) is not int or not 1 <= spec['threshold_pct'] <= 100:
                raise ValueError('Invalid budget category or threshold')
        if kind == 'reminder' and not str(spec.get('description', '')).strip():
            raise ValueError('Reminder description is required')
        # A stable commitment ID allows safe retries of the same creation request.
        ident = ident or uuid4().hex

        # Reusing the same ID is safe only when it describes the same commitment.
        with self.db.connection:
            existing = self.db.connection.execute('SELECT account_id,kind,payload FROM user_commitments WHERE id=?', (ident,)).fetchone()
            if existing:
                if existing['account_id'] != self.account_id or existing['kind'] != kind or json.loads(existing['payload']) != payload:
                    raise ValueError('Commitment identity collision')
                if clear_draft:
                    self.db.connection.execute('DELETE FROM commitment_drafts WHERE account_id=?', (self.account_id,))
                return ident

            # Replace the old commitment and save the new one in one transaction.
            if replace_id:
                if replace_id.startswith('legacy-'):
                    result = self.db.connection.execute("UPDATE autonomy_reminders SET status='cancelled' WHERE reminder_id=? AND account_id=? AND status='pending'", (replace_id[7:], self.account_id))
                else:
                    result = self.db.connection.execute("UPDATE user_commitments SET status='cancelled' WHERE id=? AND account_id=? AND status='active'",
                        (replace_id, self.account_id))
                if not result.rowcount: raise ValueError('Commitment not found')
            self.db.connection.execute('INSERT INTO user_commitments VALUES (?,?,?,?,?,?)',
                                       (ident, self.account_id, kind, json.dumps(payload, ensure_ascii=False), due, 'active'))
            if clear_draft:
                self.db.connection.execute('DELETE FROM commitment_drafts WHERE account_id=?', (self.account_id,))
        return ident

    def list(self):
        # Expose active commitments for this account, not cancelled or completed ones.
        rows = self.db.connection.execute("SELECT * FROM user_commitments WHERE account_id=? AND status='active' ORDER BY rowid", (self.account_id,)).fetchall()
        items = [{**dict(row), 'payload': json.loads(row['payload'])} for row in rows]

        # Older reminders still have their own table and remain visible here.
        if self.db.connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='autonomy_reminders'").fetchone():
            old = self.db.connection.execute("SELECT reminder_id,description,due_at FROM autonomy_reminders WHERE account_id=? AND status='pending'", (self.account_id,)).fetchall()
            items.extend({'id': 'legacy-' + row['reminder_id'], 'kind': 'reminder', 'payload': {'kind': 'reminder', 'description': row['description'], 'due_at': row['due_at']}} for row in old)
        return items

    def cancel(self, ident):
        # Cancellation changes persistent state rather than deleting history.
        with self.db.connection:
            if ident.startswith('legacy-'):
                changed = self.db.connection.execute("UPDATE autonomy_reminders SET status='cancelled' WHERE account_id=? AND reminder_id=? AND status='pending'", (self.account_id, ident[7:]))
            else:
                changed = self.db.connection.execute("UPDATE user_commitments SET status='cancelled' WHERE account_id=? AND id=? AND status='active'", (self.account_id, ident))
        return bool(changed.rowcount)

    def due(self, now, budget_status):
        # Build occurrences that can be handled at this wake.
        # The scheduler supplies local time; compare it with stored local due times.
        local_now = now.replace(tzinfo=None)
        results = []
        for item in self.list():
            if item['id'].startswith('legacy-'):
                continue  # Existing reminders retain their original queue identity.
            kind, spec = item['kind'], item['payload']
            # For budget commitments, compare current net spending with a requested threshold.
            if kind == 'threshold':
                match = next((b for b in budget_status if b['category'] == spec['category']), None)
                if not match or match['spent_cents'] < 0:
                    continue
                limit = match['limit_cents']
                # Use exact integer comparisons and handle zero-limit budgets without division.
                if not (match['spent_cents'] > 0 if limit == 0 else match['spent_cents'] * 100 >= limit * spec['threshold_pct']):
                    continue
                # A threshold occurrence is identified by its month, allowing a new alert next month.
                occurrence = local_now.strftime('%Y-%m')
                item['budget'] = match
            else:
                due = datetime.fromisoformat(item['next_due'])
                # A reminder or report is eligible only after its scheduled time.
                if due > local_now:
                    continue
                if kind == 'report':
                    # After missed wakes, use the latest due occurrence, not every past one.
                    interval = spec['interval_days']
                    due += timedelta(days=((local_now - due).days // interval) * interval)
                occurrence = due.isoformat()
            item['occurrence'] = occurrence
            # Combine commitment ID and occurrence so a periodic occurrence is reserved only once.
            item['event_id'] = 'commitment:' + item['id'] + ':' + occurrence
            results.append(item)
        return results

    def complete(self, ident, occurrence):
        # Advance or complete a commitment only after successful delivery.
        row = self.db.connection.execute("SELECT kind,payload FROM user_commitments WHERE account_id=? AND id=? AND status='active'", (self.account_id, ident)).fetchone()
        if not row:
            return
        if row['kind'] == 'report':
            # Advance from the delivered scheduled occurrence, rather than actual sending time.
            next_due = datetime.fromisoformat(occurrence) + timedelta(days=json.loads(row['payload'])['interval_days'])
            self.db.connection.execute('UPDATE user_commitments SET next_due=? WHERE id=?', (next_due.isoformat(), ident))
        elif row['kind'] == 'reminder':
            self.db.connection.execute("UPDATE user_commitments SET status='done' WHERE id=?", (ident,))
