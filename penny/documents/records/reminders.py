from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

from penny.storage.db import PennyDB
from penny.documents.records.queries import get_upcoming_document_deadlines
from penny.agent.tools.bank_tools import money

if TYPE_CHECKING:
    from penny.proactive.cycle.decision import CheckContext


class DocumentReminderProvider:
    def __init__(self, days: int = 7):
        if type(days) is not int or days < 0:
            raise ValueError("days must be a non-negative integer")
        self.days = days

    async def collect(self, context: CheckContext) -> list[dict[str, Any]]:
        """Create shared-cycle candidates at the 7-, 3- and 1-day bill milestones."""
        db = PennyDB(context.database)
        try:
            profile_id = db.get_account_info(context.account_id)["profile_id"]
            days = self.days
            rows = db.connection.execute(
                """SELECT document_id, document_type, service_type, vendor,
                          amount_cents, due_date, status, payment_status
                   FROM documents
                   WHERE profile_id = ? AND status = 'confirmed'
                     AND document_type = 'bill' AND due_date IS NOT NULL""",
                (profile_id,),
            ).fetchall()
            documents = [dict(row) for row in rows if row["payment_status"] != "paid"]
        finally:
            db.close()

        due_documents = get_upcoming_document_deadlines(
            documents, context.current_date, days
        )
        events = []
        seen = set()
        for document in due_documents:
            document_id = document["document_id"]
            due_date = date.fromisoformat(document["due_date"])
            days_until_due = (due_date - context.current_date).days
            # If earlier milestones were missed, use the closest one now due.
            stage_days = next(
                (stage for stage in (1, 3, 7)
                 if days_until_due <= stage <= self.days),
                None,
            )
            if stage_days is None:
                continue
            identity = (document_id, due_date.isoformat())
            if identity in seen:
                continue
            seen.add(identity)
            events.append({
                "source": "documents",
                "feature": "documents",
                "event_id": f"deadline:{document_id}:{due_date.isoformat()}:stage-{stage_days}",
                "facts": {
                    "document_id": document_id,
                    "document_type": document["document_type"],
                    "service_type": document["service_type"],
                    "vendor": document["vendor"],
                    "amount_cents": document["amount_cents"],
                    "amount_display": money(document["amount_cents"]) if document["amount_cents"] is not None else None,
                    "due_date": due_date.isoformat(),
                    "days_until_due": days_until_due,
                    "reminder_stage_days": stage_days,
                    "payment_status": document["payment_status"],
                },
            })
        return events
