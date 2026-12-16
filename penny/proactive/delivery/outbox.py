"""Validate and deliver messages from the persistent proactive outbox."""
from datetime import datetime, timedelta, timezone
import json


class DeliveryMixin:
    def _obsolete_document_events(self, event_ids, current_date):
        # A bill may have changed, been paid or expired while its message was queued.
        # Revalidate against the current profile before sending a previously queued bill alert.
        profile_id = self.db.get_account_info(self.account_id)['profile_id']
        obsolete = {}
        for event_id in event_ids:
            parts = event_id.split(':')
            # Only document deadline identities carry the document and date needed for this check.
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

    async def deliver(self, now, send):
        # Return delivery results for queued messages that can be sent now.
        if not self.store.state()['enabled']:
            return []
        # Use UTC timestamps for persistent delivery scheduling.
        utc = now.astimezone(timezone.utc)
        # A previous in-flight attempt may already have reached Telegram; avoid blind retries.
        with self.db.connection:
            self.db.connection.execute("UPDATE central_outbox SET status='uncertain',possibly_sent=1 WHERE account_id=? AND status='in_flight'", (self.account_id,))
            self.db.connection.execute("UPDATE central_outbox SET status='uncertain' WHERE account_id=? AND status='retry' AND possibly_sent=1", (self.account_id,))
        # Select eligible pending or retry rows, respecting their retry time and attempt limit.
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
            # Recheck user consent: commitments can be cancelled after message reservation.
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
            # Do not deliver a savings idea from an expired proposal week.
            savings_ids = [ident for ident in event_ids if ident.startswith('savings:proposal:')]
            if savings_ids and savings_ids[0].rsplit(':', 1)[-1] != now.date().strftime('%G-W%V'):
                with self.db.connection:
                    self.db.connection.execute("UPDATE central_outbox SET status='cancelled' WHERE id=?", (row['id'],))
                    self.db.connection.execute("UPDATE savings_proposals SET status='expired' WHERE account_id=? AND week=?",
                                               (self.account_id, savings_ids[0].rsplit(':', 1)[-1]))
                results.append({'id': row['id'], 'status': 'cancelled', 'reason': 'savings_proposal_expired'})
                continue
            # Revalidate bill status and due date immediately before delivery.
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
            # Persist the delivery attempt before calling the external send function.
            with self.db.connection:
                self.db.connection.execute("UPDATE central_outbox SET status='in_flight',attempts=attempts+1,next_attempt_at=?,possibly_sent=CASE WHEN status='in_flight' THEN 1 ELSE possibly_sent END WHERE id=?", ((utc + timedelta(seconds=120)).isoformat(), row['id']))
            # Once an attempt starts, an error may mean Telegram got the message.
            try:
                await send(message)
            except Exception as exc:
                # Keep the outcome uncertain rather than automatically sending twice.
                status = 'uncertain'
                with self.db.connection:
                    self.db.connection.execute('UPDATE central_outbox SET status=?,next_attempt_at=?,possibly_sent=1 WHERE id=?', (status, (utc + timedelta(seconds=30)).isoformat(), row['id']))
                results.append({'id': row['id'], 'status': status, 'error': type(exc).__name__})
                continue
            # After confirmed success, update queue and event states together in a transaction.
            with self.db.connection:
                self.db.connection.execute("UPDATE central_outbox SET status='sent',next_attempt_at=NULL WHERE id=?", (row['id'],))
                for ident in event_ids:
                    self.db.connection.execute("UPDATE central_handled SET status='sent' WHERE account_id=? AND event_id=?", (self.account_id, ident))
                    # Advance recurring commitments or finish one-off reminders only after successful sending.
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
        # Return delivery outcomes separately from the earlier wake decisions.
        return results

