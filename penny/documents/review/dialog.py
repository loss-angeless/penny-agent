"""Persist the user's current document review across Telegram messages."""
import json

from penny.core.dialogs.wizard import cents
from penny.documents.ingestion.pipeline import EDITABLE_FIELDS, DocumentPipeline


class DocumentReview:
    def __init__(self, db, account_id):
        self.db = db
        self.account_id = account_id
        self.profile_id = db.get_account_info(account_id)['profile_id']
        self.pipeline = DocumentPipeline(db, self.profile_id)
        db.connection.execute('''CREATE TABLE IF NOT EXISTS document_review (
            account_id TEXT PRIMARY KEY, document_id TEXT NOT NULL, corrections TEXT NOT NULL)''')

    def state(self):
        row = self.db.connection.execute('SELECT * FROM document_review WHERE account_id=?', (self.account_id,)).fetchone()
        return dict(row) if row else None

    def start(self, document_id):
        with self.db.connection:
            self.db.connection.execute('INSERT OR REPLACE INTO document_review VALUES (?,?,?)', (self.account_id, document_id, '{}'))

    def handles(self, text):
        if not self.state():
            return False
        lower = text.strip().lower()
        return lower in ('confirm', 'conferma', 'cancel', 'annulla') or '=' in text

    def handle(self, text):
        state = self.state()
        if not state:
            return None
        text = text.strip()
        if text.lower() in ('cancel', 'annulla'):
            self.pipeline.reject(state['document_id'], self.profile_id)
            with self.db.connection:
                self.db.connection.execute('DELETE FROM document_review WHERE account_id=?', (self.account_id,))
            return 'Document review cancelled; the document was not confirmed.'
        corrections = json.loads(state['corrections'])
        if text.lower() in ('confirm', 'conferma'):
            try:
                self.pipeline.confirm(state['document_id'], corrections)
            except ValueError as exc:
                return f'Cannot confirm document: {exc}'
            with self.db.connection:
                self.db.connection.execute('DELETE FROM document_review WHERE account_id=?', (self.account_id,))
            return 'Document confirmed and saved.'
        field, value = (part.strip() for part in text.split('=', 1))
        field = field.lower()
        if field not in EDITABLE_FIELDS:
            return 'Unknown field. Use one of: ' + ', '.join(sorted(EDITABLE_FIELDS))
        if value.lower() in ('none', 'null', 'nessuno'):
            value = None
        elif field == 'amount_cents':
            try:
                value = cents(value)
            except ValueError:
                return 'Enter amount_cents as an amount in EUR, for example amount_cents=96.50.'
        elif field in ('category', 'service_type', 'document_type'):
            value = value.lower()
        row = self.db.get_document(state['document_id'])
        if row is None or row['profile_id'] != self.profile_id:
            return 'Document not found.'
        from penny.storage.contracts import validate_document
        try:
            validate_document({**row, **corrections, field: value})
        except ValueError as exc:
            return f'Invalid correction: {exc}'
        corrections[field] = value
        with self.db.connection:
            self.db.connection.execute('UPDATE document_review SET corrections=? WHERE account_id=?', (json.dumps(corrections), self.account_id))
        return f'Updated {field}. Enter another field=value, confirm, or cancel.'


def format_proposal(response):
    fields = response['fields']
    rows = []
    for key in ('document_type', 'vendor', 'service_type', 'amount_cents', 'issue_date', 'due_date', 'category'):
        value = fields.get(key)
        if key == 'amount_cents' and value is not None:
            value = f'{value // 100}.{value % 100:02d} EUR'
        rows.append(f'{key}: {value if value is not None else "unknown"}')
    warnings = []
    for label, key in (('Missing', 'missing_fields'), ('Ambiguous', 'ambiguous_fields')):
        if fields.get(key):
            warnings.append(f'{label}: ' + ', '.join(fields[key]))
    return ('Document proposal:\n' + '\n'.join(rows + warnings) +
            '\nReply confirm to save, cancel to reject, or field=value to correct a field. '
            'For amount_cents enter EUR, for example amount_cents=96.50.')
