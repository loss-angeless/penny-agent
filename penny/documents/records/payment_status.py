"""Explicit payment-status updates for confirmed bills."""
from datetime import date
import re


SERVICE_TERMS = {
    "electricity": re.compile(r"(?i)\b(?:electricity|electric|luce|elettric\w*)\b"),
    "gas": re.compile(r"(?i)\b(?:gas|metano)\b"),
    "water": re.compile(r"(?i)\b(?:water|acqua)\b"),
}
MONTHS = {
    "january": 1, "jan": 1, "gennaio": 1, "gen": 1,
    "february": 2, "feb": 2, "febbraio": 2,
    "march": 3, "mar": 3, "marzo": 3,
    "april": 4, "apr": 4, "aprile": 4,
    "may": 5, "maggio": 5,
    "june": 6, "jun": 6, "giugno": 6,
    "july": 7, "jul": 7, "luglio": 7, "lug": 7,
    "august": 8, "aug": 8, "agosto": 8,
    "september": 9, "sep": 9, "sept": 9, "settembre": 9, "set": 9,
    "october": 10, "oct": 10, "ottobre": 10, "ott": 10,
    "november": 11, "nov": 11, "novembre": 11,
    "december": 12, "dec": 12, "dicembre": 12, "dic": 12,
}
MONTH_PATTERN = "|".join(sorted(MONTHS, key=len, reverse=True))
DEADLINE_DATE = re.compile(
    rf"(?i)\b(?:scadenza(?:\s+(?:il|del|al))?|due\s+date(?:\s+(?:is|of|on))?|"
    rf"due(?:\s+on)?)\s*(?:the\s+)?"
    rf"(?:(?P<year_iso>\d{{4}})-(?P<month_iso>\d{{2}})-(?P<day_iso>\d{{2}})|"
    rf"(?P<day_first>\d{{1,2}})[/\-.](?P<month_num>\d{{1,2}})"
    rf"(?:[/\-.](?P<year_num>\d{{4}}))?|"
    rf"(?:(?P<day>\d{{1,2}})\s+(?P<month>{MONTH_PATTERN})|"
    rf"(?P<month_first>{MONTH_PATTERN})\s+(?P<day_after>\d{{1,2}}))"
    rf"(?:,?\s+(?P<year>\d{{4}}))?)(?![\w/-]|\.\d)"
)
DEADLINE_MARKER = re.compile(r"(?i)\b(?:scadenza|scade|due(?:\s+date)?|expires?)\b")
DATE_LIKE = re.compile(r"\b\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4}\b")


def _referenced_due_date(text):
    """Parse an explicitly labelled due date; a missing year stays optional."""
    match = DEADLINE_DATE.search(text)
    if not match:
        if DEADLINE_MARKER.search(text) or DATE_LIKE.search(text):
            raise ValueError("invalid_due_date")
        return None

    if match.group("year_iso"):
        day = int(match.group("day_iso"))
        month = int(match.group("month_iso"))
        year = int(match.group("year_iso"))
    elif match.group("day_first"):
        day = int(match.group("day_first"))
        month = int(match.group("month_num"))
        year = int(match.group("year_num")) if match.group("year_num") else None
    else:
        day = int(match.group("day") or match.group("day_after"))
        month_name = match.group("month") or match.group("month_first")
        month = MONTHS[month_name.casefold()]
        year = int(match.group("year")) if match.group("year") else None

    try:
        date(year or 2000, month, day)
    except ValueError as exc:
        raise ValueError("invalid_due_date") from exc
    return month, day, year


def record_bill_payment_status(db, profile_id, document_id, payment_status):
    """Update only a confirmed bill belonging to this profile, in one transaction."""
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
    """Resolve a clear bill reference; refuse missing or ambiguous matches safely.

    Service, vendor and any explicitly stated due date narrow the candidate set.
    The status is changed only when exactly one confirmed bill remains.
    """
    if not isinstance(reference, str) or not reference.strip() or len(reference) > 500:
        return {"error": "bill_reference_required"}
    if payment_status not in ("paid", "unpaid"):
        return {"error": "invalid_payment_status"}

    text = " ".join(reference.casefold().split())
    try:
        due_date = _referenced_due_date(text)
    except ValueError:
        return {"error": "invalid_due_date"}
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
        and (
            due_date is None
            or (
                row["due_date"] is not None
                and (stored_date := date.fromisoformat(row["due_date"])).month == due_date[0]
                and stored_date.day == due_date[1]
                and (due_date[2] is None or stored_date.year == due_date[2])
            )
        )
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
