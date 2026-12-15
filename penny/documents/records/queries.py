from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping


def _as_date(value: str | date, label: str) -> date:
    if isinstance(value, datetime):
        raise ValueError(f"{label} must be a date or YYYY-MM-DD string")
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
            if parsed.isoformat() == value:
                return parsed
        except ValueError:
            pass
    raise ValueError(f"{label} must be a valid YYYY-MM-DD date")


def _document_date(document: Mapping[str, Any], field: str) -> date | None:
    value = document.get(field)
    if value is None:
        return None
    return _as_date(value, field)


def _is_available(document: Mapping[str, Any]) -> bool:
    return "status" not in document or document["status"] == "confirmed"


def get_latest_bill(
    documents: Iterable[Mapping[str, Any]],
    utility_type: str,
) -> dict[str, Any] | None:
    """Return the latest confirmed bill for a utility, or None if none is found."""
    if not isinstance(utility_type, str) or not utility_type.strip():
        raise ValueError("utility_type must be a non-empty string")
    requested_utility = utility_type.strip().casefold()

    matches = []
    for document in documents:
        if not _is_available(document):
            continue
        if document.get("document_type") != "bill":
            continue
        service_type = document.get("service_type")
        if not isinstance(service_type, str) or service_type.strip().casefold() != requested_utility:
            continue
        issue_date = _document_date(document, "issue_date")
        if issue_date is not None:
            matches.append((issue_date, str(document.get("document_id", "")), dict(document)))

    if not matches:
        return None
    return max(matches, key=lambda match: (match[0], match[1]))[2]


def get_upcoming_document_deadlines(
    documents: Iterable[Mapping[str, Any]],
    as_of_date: str | date,
    days: int,
) -> list[dict[str, Any]]:
    """Return confirmed documents due inclusively from as_of_date through days later."""
    start = _as_date(as_of_date, "as_of_date")
    if type(days) is not int or days < 0:
        raise ValueError("days must be a non-negative integer")
    end = start + timedelta(days=days)

    # A document with review state is actionable only after confirmation.
    upcoming = []
    for document in documents:
        if not _is_available(document):
            continue
        due_date = _document_date(document, "due_date")
        if due_date is not None and start <= due_date <= end:
            upcoming.append((due_date, str(document.get("document_id", "")), dict(document)))

    upcoming.sort(key=lambda item: (item[0], item[1]))
    return [document for _, _, document in upcoming]


def get_document_info(
    documents: Iterable[Mapping[str, Any]],
    document_id: str,
) -> dict[str, Any] | None:
    """Return a confirmed document by ID, or None if it is unavailable or absent."""
    if not isinstance(document_id, str) or not document_id.strip():
        raise ValueError("document_id must be a non-empty string")
    for document in documents:
        if document.get("document_id") == document_id and _is_available(document):
            return dict(document)
    return None
