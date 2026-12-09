"""Explicit payment-status updates for confirmed bills."""
import re


SERVICE_TERMS = {
    "electricity": re.compile(r"(?i)\b(?:electricity|electric|luce|elettric\w*)\b"),
    "gas": re.compile(r"(?i)\b(?:gas|metano)\b"),
    "water": re.compile(r"(?i)\b(?:water|acqua)\b"),
}


def record_bill_payment_status(db, profile_id, document_id, payment_status):
    if not isinstance(document_id, str) or not document_id.strip():
        return {"error": "invalid_document_id"}
    if payment_status not in ("paid", "unpaid"):
        return {"error": "invalid_payment_status"}

    with db.connection:
        row = db.connection.execute(
            "SELECT payment_status FROM documents "
            "WHERE document_id=? AND profile_id=? AND document_type='bill' AND status='confirmed'",
            (document_id, profile_id),
        ).fetchone()
        if row is None:
            return {"error": "bill_not_found"}

        changed = row["payment_status"] != payment_status
        if changed:
            db.connection.execute(
                "UPDATE documents SET payment_status=? "
                "WHERE document_id=? AND profile_id=? AND document_type='bill' AND status='confirmed'",
                (payment_status, document_id, profile_id),
            )

    return {"payment_status": payment_status, "changed": changed}


def record_bill_payment_status_by_reference(db, profile_id, reference, payment_status):
    if not isinstance(reference, str) or not reference.strip() or len(reference) > 500:
        return {"error": "bill_reference_required"}
    if payment_status not in ("paid", "unpaid"):
        return {"error": "invalid_payment_status"}

    text = " ".join(reference.casefold().split())
    services = {
        service for service, pattern in SERVICE_TERMS.items() if pattern.search(text)
    }
    rows = db.connection.execute(
        "SELECT document_id, service_type, vendor, issue_date, due_date, amount_cents "
        "FROM documents WHERE profile_id=? AND document_type='bill' AND status='confirmed'",
        (profile_id,),
    ).fetchall()
    vendors = {
        " ".join(row["vendor"].casefold().split())
        for row in rows
        if row["vendor"] and " ".join(row["vendor"].casefold().split()) in text
    }
    if not services and not vendors:
        return {"error": "bill_reference_required"}

    matches = [
        row for row in rows
        if (not services or row["service_type"] in services)
        and (not vendors or " ".join((row["vendor"] or "").casefold().split()) in vendors)
    ]
    if not matches:
        return {"error": "bill_not_found"}
    if len(matches) > 1:
        return {
            "error": "ambiguous_bill",
            "bills": [
                {
                    "service_type": row["service_type"],
                    "vendor": row["vendor"],
                    "issue_date": row["issue_date"],
                    "due_date": row["due_date"],
                    "amount_cents": row["amount_cents"],
                }
                for row in matches
            ],
        }
    return record_bill_payment_status(
        db, profile_id, matches[0]["document_id"], payment_status
    )
