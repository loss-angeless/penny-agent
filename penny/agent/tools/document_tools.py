"""Read-only document tools scoped to the current account."""
from datetime import timedelta

from langchain_core.tools import tool

from penny.agent.tools.bank_tools import money
from penny.documents.queries import get_latest_bill, get_upcoming_document_deadlines as find_deadlines


def document_tools(db, account_id, clock):
    profile_id = db.get_account_info(account_id)['profile_id']

    def documents():
        return [dict(row) for row in db.connection.execute(
            "SELECT document_id, document_type, service_type, vendor, amount_cents, issue_date, due_date, category, status "
            "FROM documents WHERE profile_id=? AND status='confirmed'", (profile_id,)
        )]

    def display(row):
        if row is not None and row['amount_cents'] is not None:
            return {**row, 'amount_display': money(row['amount_cents'])}
        return row

    @tool
    async def get_document_info(document_id: str | None = None, document_type: str | None = None,
                                service_type: str | None = None, latest_only: bool = False) -> dict:
        """Find confirmed documents. For the latest utility bill use service_type and latest_only=true."""
        rows = documents()
        if document_id:
            rows = [row for row in rows if row['document_id'] == document_id]
        if document_type:
            rows = [row for row in rows if row['document_type'] == document_type.strip().lower()]
        if service_type:
            service = service_type.strip().lower()
            if latest_only and not document_id and (not document_type or document_type.strip().lower() == 'bill'):
                return {'documents': [display(row)] if (row := get_latest_bill(rows, service)) else []}
            rows = [row for row in rows if (row['service_type'] or '').lower() == service]
        rows.sort(key=lambda row: (row['issue_date'] or '', row['document_id']), reverse=True)
        if latest_only:
            rows = rows[:1]
        return {'documents': [display(row) for row in rows]}

    @tool
    async def get_upcoming_document_deadlines(days: int = 7) -> dict:
        """List confirmed documents due between today and the next given number of days."""
        if not 0 <= days <= 365:
            return {'error': 'days must be between 0 and 365'}
        rows = find_deadlines(documents(), clock['date'], days)
        return {'documents': [display(row) for row in rows],
                'period_start': clock['date'].isoformat(),
                'period_end_inclusive': (clock['date'] + timedelta(days=days)).isoformat()}

    return [get_document_info, get_upcoming_document_deadlines]
