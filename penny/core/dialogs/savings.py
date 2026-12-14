"""Explicitly confirmed savings transfers and durable proposal state."""
from uuid import uuid4
from datetime import date

from penny.agent.tools.bank_tools import money
from penny.bank.client import call_bank
from penny.core.dialogs.wizard import cents


class Savings:
    def __init__(self, db, account_id):
        self.db, self.account_id = db, account_id
        db.connection.executescript('''
            CREATE TABLE IF NOT EXISTS savings_drafts (
                account_id TEXT PRIMARY KEY, step TEXT NOT NULL, direction TEXT,
                amount_cents INTEGER, transfer_id TEXT, week TEXT
            );
            CREATE TABLE IF NOT EXISTS savings_proposals (
                account_id TEXT NOT NULL, week TEXT NOT NULL, amount_cents INTEGER NOT NULL,
                status TEXT NOT NULL, PRIMARY KEY(account_id, week)
            );
            CREATE TABLE IF NOT EXISTS savings_settings (
                account_id TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0
            );
        ''')

    def draft(self):
        row = self.db.connection.execute('SELECT * FROM savings_drafts WHERE account_id=?', (self.account_id,)).fetchone()
        return dict(row) if row else None

    def set_draft(self, step, direction=None, amount=None, transfer_id=None, week=None):
        with self.db.connection:
            self.db.connection.execute('INSERT OR REPLACE INTO savings_drafts VALUES (?,?,?,?,?,?)',
                                       (self.account_id, step, direction, amount, transfer_id, week))

    def clear(self):
        with self.db.connection:
            self.db.connection.execute('DELETE FROM savings_drafts WHERE account_id=?', (self.account_id,))

    def handles(self, text):
        command = text.strip().lower()
        return command == '/savings' or (not command.startswith('/') and self.draft() is not None)

    async def handle(self, text, bank, day=None):
        # The draft keeps the menu, amount and confirmation steps across messages.
        text = text.strip().lower()
        draft = self.draft()
        if text == '/savings':
            if draft:
                if draft['step'] == 'executing':
                    return 'The previous transfer needs verification. Reply confirm to retry safely.'
                return 'Finish the pending savings action with confirm, change or cancel.'
            info = await call_bank(bank, 'get_savings', {'account_id': self.account_id})
            with self.db.connection:
                self.db.connection.execute('INSERT OR REPLACE INTO savings_settings VALUES (?,1)', (self.account_id,))
            week = (day or date.today()).strftime('%G-W%V')
            proposal = self.db.connection.execute(
                "SELECT amount_cents FROM savings_proposals WHERE account_id=? AND week=? AND status='offered'",
                (self.account_id, week)).fetchone()
            if proposal:
                self.set_draft('confirm', 'to_savings', proposal['amount_cents'], uuid4().hex, week)
                with self.db.connection:
                    self.db.connection.execute("UPDATE savings_proposals SET status='opened' WHERE account_id=? AND week=?", (self.account_id, week))
                return (f"Savings balance: {money(info['balance_cents'])}. Suggested transfer: {money(proposal['amount_cents'])}. "
                        'Reply confirm, change, or cancel.')
            movements = info['transfers'][-5:]
            history = '\n'.join(f"{row['posted_at']}: {'deposit' if row['amount_cents'] > 0 else 'withdrawal'} {money(abs(row['amount_cents']))}" for row in movements)
            self.set_draft('menu')
            return (f"Savings balance: {money(info['balance_cents'])}.\n" +
                    (f'Recent transfers:\n{history}\n' if history else 'No savings transfers yet.\n') +
                    'Choose deposit, withdraw, or cancel.')
        if not draft:
            return None
        if draft['step'] == 'executing' and text != 'confirm':
            return 'The previous transfer needs verification. Reply confirm to retry safely.'
        if text == 'cancel':
            self.clear()
            return 'Savings action cancelled.'
        if draft['step'] == 'menu':
            if text not in ('deposit', 'withdraw'):
                return 'Choose deposit, withdraw, or cancel.'
            direction = 'to_savings' if text == 'deposit' else 'from_savings'
            self.set_draft('amount', direction)
            return 'Enter the amount in EUR, or cancel.'
        if draft['step'] == 'confirm' and text == 'change':
            self.set_draft('amount', draft['direction'])
            return 'Enter the new amount in EUR, or cancel.'
        if draft['step'] == 'amount':
            try:
                amount = cents(text)
                if amount <= 0:
                    raise ValueError
            except ValueError:
                return 'Enter a positive amount in EUR, or cancel.'
            self.set_draft('confirm', draft['direction'], amount, uuid4().hex)
            direction = 'to savings' if draft['direction'] == 'to_savings' else 'to your account'
            return f'Transfer {money(amount)} {direction}? Reply confirm, change, or cancel.'
        if draft['step'] in ('confirm', 'executing') and text == 'confirm':
            # Keep the same ID until both the bank write and local synchronization succeed.
            self.set_draft('executing', draft['direction'], draft['amount_cents'], draft['transfer_id'], draft['week'])
            try:
                result = await call_bank(bank, 'transfer_savings', {
                    'account_id': self.account_id, 'transfer_id': draft['transfer_id'],
                    'direction': draft['direction'], 'amount_cents': draft['amount_cents']})
            except RuntimeError:
                # Restore editability only if the authoritative bank confirms the ID is absent.
                savings = await call_bank(bank, 'get_savings', {'account_id': self.account_id})
                if not any(row['transfer_id'] == draft['transfer_id'] for row in savings['transfers']):
                    self.set_draft('confirm', draft['direction'], draft['amount_cents'], draft['transfer_id'], draft['week'])
                raise
            savings = await call_bank(bank, 'get_savings', {'account_id': self.account_id})
            # Sync the bank's transfer history before clearing the pending action.
            self.db.import_savings_transfers(self.account_id, savings['transfers'])
            self.clear()
            return (f"Transfer completed. Bank balance: {money(result['account_balance_cents'])}. "
                    f"Savings balance: {money(result['savings_balance_cents'])}.")
        return 'Reply confirm, change, or cancel.'
