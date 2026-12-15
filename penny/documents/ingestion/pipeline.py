"""Document extraction, durable review and confirmation for a single profile."""
from __future__ import annotations

import hashlib
from pathlib import Path
from uuid import uuid4

from penny.storage.contracts import validate_document
from penny.documents.ingestion.extract import extract_text, extract_text_from_image
from penny.documents.ingestion.parse import extract_fields


EDITABLE_FIELDS = frozenset({
    'document_type', 'service_type', 'vendor', 'amount_cents',
    'issue_date', 'due_date', 'category',
})


class DocumentPipeline:
    """Store untrusted extraction results as pending until explicitly confirmed."""

    def __init__(self, db, profile_id=None):
        self.db = db
        self.profile_id = profile_id

    def propose(self, path, profile_id):
        """Extract a proposal, reusing file-hash matches instead of duplicating records."""
        if self.profile_id is not None and profile_id != self.profile_id:
            raise ValueError('Document profile does not match the session')
        path = Path(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        existing = self.db.connection.execute(
            'SELECT * FROM documents WHERE profile_id=? AND file_sha256=?', (profile_id, digest)
        ).fetchone()
        if existing:
            row = dict(existing)
            if row['status'] == 'rejected':
                with self.db.connection:
                    self.db.connection.execute("UPDATE documents SET status='pending_review', file_path=? WHERE document_id=? AND profile_id=? AND status='rejected'", (str(path.resolve()), row['document_id'], profile_id))
                row['status'] = 'pending_review'
            if row['status'] == 'pending_review':
                return {'type': 'document_proposal', 'document_id': row['document_id'],
                        'fields': {key: row[key] for key in EDITABLE_FIELDS}, 'needs_confirmation': True}
            return {'type': 'document_duplicate', 'document_id': row['document_id'], 'status': row['status']}

        if path.suffix.lower() == '.pdf':
            text = extract_text(path)
        elif path.suffix.lower() in ('.png', '.jpg', '.jpeg'):
            text = extract_text_from_image(path)
        else:
            raise ValueError('Unsupported document format')
        fields = extract_fields(text)
        record = {
            'document_id': str(uuid4()), 'profile_id': profile_id,
            'document_type': fields['document_type'], 'service_type': fields['service_type'],
            'vendor': fields['vendor'], 'amount_cents': fields['amount_cents'],
            'issue_date': fields['issue_date'], 'due_date': fields['due_date'],
            'category': fields['category'], 'file_path': str(path.resolve()),
            'file_sha256': digest, 'linked_transaction_id': None, 'status': 'pending_review',
        }
        self.db.save_document(record)
        return {'type': 'document_proposal', 'document_id': record['document_id'],
                'fields': fields, 'needs_confirmation': True}

    def confirm(self, document_id, corrections, profile_id=None):
        """Validate user corrections and atomically confirm a pending document."""
        profile_id = profile_id or self.profile_id
        row = self.db.get_document(document_id)
        if row is None or (profile_id is not None and row['profile_id'] != profile_id):
            raise ValueError('Document not found')
        if row['status'] != 'pending_review':
            raise ValueError('Document is not awaiting review')
        if not isinstance(corrections, dict) or set(corrections) - EDITABLE_FIELDS:
            raise ValueError('Unsupported document correction')
        row.update(corrections)
        row['status'] = 'confirmed'
        validate_document(row)
        with self.db.connection:
            columns = sorted(EDITABLE_FIELDS)
            result = self.db.connection.execute(
                'UPDATE documents SET ' + ', '.join(f'{key}=?' for key in columns) +
                ', status=? WHERE document_id=? AND profile_id=? AND status=?',
                (*[row[key] for key in columns], 'confirmed', document_id, row['profile_id'], 'pending_review'),
            )
            if result.rowcount != 1:
                raise ValueError('Document is no longer awaiting review')
        return {'type': 'document_confirmed', 'document_id': document_id, 'fields': {key: row[key] for key in EDITABLE_FIELDS}}

    def reject(self, document_id, profile_id):
        """Reject only a pending document owned by the requested profile."""
        with self.db.connection:
            result = self.db.connection.execute(
                "UPDATE documents SET status='rejected' WHERE document_id=? AND profile_id=? AND status='pending_review'",
                (document_id, profile_id),
            )
        if not result.rowcount:
            raise ValueError('Document not found or not awaiting review')
        return {'type': 'document_rejected', 'document_id': document_id}
