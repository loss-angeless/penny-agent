from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

from penny.core.db import PennyDB
from penny.documents.queries import get_upcoming_document_deadlines
from penny.agent.bank_tools import money

if TYPE_CHECKING:
    from penny.core.proactive import CheckContext


class DocumentReminderProvider:
    def __init__(self, days: int = 7):
        if type(days) is not int or days < 0:
            raise ValueError("days must be a non-negative integer")
        self.days = days

    async def collect(self, context: CheckContext) -> list[dict[str, Any]]:
        db = PennyDB(context.database)
        try:
            profile_id = db.get_account_info(context.account_id)["profile_id"]
            days = self.days
            if db.connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='proactive_preferences'").fetchone():
                setting = db.connection.execute("SELECT enabled,frequency_days FROM proactive_preferences WHERE account_id=? AND feature='documents'", (context.account_id,)).fetchone()
                if not setting or not setting['enabled']:
                    return []
                days = setting['frequency_days']
            rows = db.connection.execute(
                """SELECT document_id, document_type, service_type, vendor,
                          amount_cents, due_date, status
                   FROM documents
                   WHERE profile_id = ? AND status = 'confirmed'
                     AND due_date IS NOT NULL""",
                (profile_id,),
            ).fetchall()
            documents = [dict(row) for row in rows]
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
            identity = (document_id, due_date.isoformat())
            if identity in seen:
                continue
            seen.add(identity)
            events.append({
                "source": "documents",
                "feature": "documents",
                "event_id": f"deadline:{document_id}:{due_date.isoformat()}",
                "facts": {
                    "document_id": document_id,
                    "document_type": document["document_type"],
                    "service_type": document["service_type"],
                    "vendor": document["vendor"],
                    "amount_cents": document["amount_cents"],
                    "amount_display": money(document["amount_cents"]) if document["amount_cents"] is not None else None,
                    "due_date": due_date.isoformat(),
                    "days_until_due": (due_date - context.current_date).days,
                },
            })
        return events
