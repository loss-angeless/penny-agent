"""Document tools scoped to the current account; payment updates are opt-in."""
from datetime import timedelta

from langchain_core.tools import tool

from penny.agent.tools.bank_tools import money
from penny.documents.records.payment_status import (
    record_bill_payment_status,
    record_bill_payment_status_by_reference,
)
from penny.documents.records.queries import get_latest_bill, get_upcoming_document_deadlines as find_deadlines


def document_tools(db, account_id, clock, *, allow_payment_updates=False):
    profile_id = db.get_account_info(account_id)['profile_id']

    def documents():
        return [dict(row) for row in db.connection.execute(
            "SELECT document_id, document_type, service_type, vendor, amount_cents, issue_date, due_date, "
            "category, status, payment_status "
            "FROM documents WHERE profile_id=? AND status='confirmed'", (profile_id,)
        )]

    def display(row):
        if row is None:
            return None
        if row['document_type'] != 'bill':
            row = {key: value for key, value in row.items() if key != 'payment_status'}
        if row['amount_cents'] is not None:
            return {**row, 'amount_display': money(row['amount_cents'])}
        return row

    @tool
    async def get_document_info(document_id: str | None = None, document_type: str | None = None,
                                service_type: str | None = None, vendor: str | None = None,
                                latest_only: bool = False) -> dict:
        """Find confirmed documents. document_type must be bill, receipt, invoice, contract, or unknown. vendor is a case-insensitive partial match. Bill results include payment_status."""
        rows = documents()
        if document_id:
            rows = [row for row in rows if row['document_id'] == document_id]
        if document_type:
            document_type = document_type.strip().lower()
            if document_type in {'utility', 'utilities'}:
                document_type = 'bill'
            if document_type not in {'bill', 'receipt', 'invoice', 'contract', 'unknown'}:
                return {'error': 'invalid_document_type'}
            rows = [row for row in rows if row['document_type'] == document_type]
        if vendor is not None:
            vendor_filter = ' '.join(vendor.casefold().split())
            if not vendor_filter:
                return {'error': 'invalid_vendor'}
            rows = [
                row for row in rows
                if vendor_filter in ' '.join((row['vendor'] or '').casefold().split())
            ]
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
    async def set_bill_payment_status(payment_status: str, reference: str | None = None,
                                      document_id: str | None = None) -> dict:
        """Record an explicit paid/unpaid statement for a uniquely identified confirmed bill."""
        if reference is not None:
            return record_bill_payment_status_by_reference(
                db, profile_id, reference, payment_status
            )
        if document_id is not None:
            return record_bill_payment_status(db, profile_id, document_id, payment_status)
        return {'error': 'bill_reference_required'}

    @tool
    async def get_upcoming_document_deadlines(days: int = 7) -> dict:
        """List confirmed documents due between today and the next given number of days."""
        if not 0 <= days <= 365:
            return {'error': 'days must be between 0 and 365'}
        rows = find_deadlines(documents(), clock['date'], days)
        return {'documents': [display(row) for row in rows],
                'period_start': clock['date'].isoformat(),
                'period_end_inclusive': (clock['date'] + timedelta(days=days)).isoformat()}

    tools = [get_document_info, get_upcoming_document_deadlines]
    if allow_payment_updates:
        tools.insert(1, set_bill_payment_status)
    return tools
