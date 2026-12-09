"""Explicit payment-status updates for confirmed bills."""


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
