from __future__ import annotations

import re
import unicodedata
from datetime import date

from penny.storage.contracts import load_categories
from penny.documents.category_vocab import resolve_category


_DOCUMENT_TYPE_PATTERNS = {
    "receipt": (
        r"\breceipt\b", r"\bscontrino\b", r"\bricevuta\b",
        r"\bproof of purchase\b",
    ),
    "invoice": (
        r"\binvoice\b", r"\bfattura\b",
    ),
    "bill": (
        r"\butility bill\b", r"\bbill\b", r"\bbolletta\b",
        r"\bavviso di pagamento\b",
    ),
}

_DATE_PATTERN = re.compile(
    r"(?<!\d)(?:"
    r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})"
    r"|(\d{1,2})[./-](\d{1,2})[./-](20\d{2})"
    r")(?!\d)"
)
_MONEY_PATTERN = re.compile(
    r"(?<![\w/])(?:€\s*)?(-?\d[\d., '\u00a0]*\d|-\d|[\d])"
    r"(?:\s*(?:€|EUR|euro))?(?!\w)",
    re.IGNORECASE,
)

_TOTAL_LABELS = (
    "totale da pagare", "importo dovuto", "total amount due", "amount due",
    "total due", "grand total", "final total", "importo totale",
    "totale", "total", "da pagare", "payable",
)
_DUE_LABELS = ("scadenza", "da pagare entro", "due date", "payment due", "pay by")
_ISSUE_LABELS = (
    "data emissione", "data documento", "invoice date", "issued on",
    "issue date", "document date", "data fattura",
)
_PERIOD_LABELS = (
    "billing period", "periodo di fatturazione", "periodo di competenza",
    "periodo fatturato", "periodo",
)

_CATEGORY_KEYWORDS = {
    "utilities": ("electricity", "electric", "energia", "luce", "gas", "water", "acqua", "utility"),
    "housing": ("rent", "affitto", "housing", "canone di locazione"),
    "groceries": ("grocery", "groceries", "supermarket", "supermercato", "alimentari"),
    "transport": ("transport", "trasporto", "taxi", "fuel", "carburante", "train", "treno", "bus"),
    "health": ("health", "pharmacy", "farmacia", "medical", "sanitario", "clinic"),
    "subscriptions": ("subscription", "abbonamento", "netflix", "spotify"),
    "leisure": ("leisure", "cinema", "restaurant", "ristorante", "entertainment"),
    "shopping": ("shopping", "clothing", "abbigliamento", "clothes"),
}
_SERVICE_KEYWORDS = {
    "electricity": ("electricity", "electric", "energia elettrica", "luce"),
    "gas": ("gas",),
    "water": ("water", "acqua"),
}
_GENERIC_HEADER = re.compile(
    r"^(?:invoice|fattura|bill|bolletta|receipt|scontrino|ricevuta|"
    r"tax invoice|commercial invoice)(?:\s*(?:no\.?|n\.|#|number).*)?$",
    re.IGNORECASE,
)


def _normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _contains_any(text: str, phrases: tuple[str, ...]) -> bool:
    normalized = _normalize(text)
    return any(_normalize(phrase) in normalized for phrase in phrases)


def _find_label_value(lines: list[str], labels: tuple[str, ...]) -> str | None:
    for line in lines:
        normalized = _normalize(line)
        for label in sorted(labels, key=len, reverse=True):
            match = re.search(rf"(?<!\w){re.escape(_normalize(label))}(?!\w)", normalized)
            if match:
                original_match = re.search(
                    re.escape(label), line, flags=re.IGNORECASE
                )
                if original_match:
                    value = line[original_match.end():].lstrip(" \t:：-–")
                else:
                    value = line[match.end():].lstrip(" \t:：-–")
                if value:
                    return value
    return None


def _parse_date(value: str) -> str | None:
    match = _DATE_PATTERN.search(value)
    if not match:
        return None

    if match.group(1):
        year, month, day = map(int, match.group(1, 2, 3))
    else:
        day, month, year = map(int, match.group(4, 5, 6))
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _dates(value: str) -> list[str]:
    found = []
    for match in _DATE_PATTERN.finditer(value):
        parsed = _parse_date(match.group())
        if parsed and parsed not in found:
            found.append(parsed)
    return found


def _field_date(lines: list[str], labels: tuple[str, ...], excluded: tuple[str, ...] = ()) -> tuple[str | None, bool]:
    """Return a date only when matching labelled lines yield one unambiguous value."""
    candidates = []
    for line in lines:
        normalized = _normalize(line)
        if _contains_any(normalized, excluded):
            continue
        if _contains_any(normalized, labels):
            candidates.extend(_dates(line))
    unique = list(dict.fromkeys(candidates))
    return (unique[0] if len(unique) == 1 else None, len(unique) > 1)


def _money_to_cents(value: str) -> int | None:
    cleaned = value.replace("\u00a0", "").replace(" ", "").replace("'", "")
    if cleaned.startswith("-"):
        return None

    comma = cleaned.rfind(",")
    dot = cleaned.rfind(".")
    decimal_separator = None
    if comma >= 0 and dot >= 0:
        decimal_separator = "," if comma > dot else "."
    elif comma >= 0 and len(cleaned) - comma - 1 in (1, 2):
        decimal_separator = ","
    elif dot >= 0 and len(cleaned) - dot - 1 in (1, 2):
        decimal_separator = "."

    if decimal_separator:
        thousands_separator = "." if decimal_separator == "," else ","
        normalized = cleaned.replace(thousands_separator, "").replace(decimal_separator, ".")
    else:
        normalized = cleaned.replace(",", "").replace(".", "")

    try:
        whole, _, fraction = normalized.partition(".")
        cents_fraction = (fraction + "00")[:2]
        return int(whole) * 100 + int(cents_fraction)
    except (ValueError, OverflowError):
        return None


def _extract_amount(lines: list[str]) -> tuple[int | None, bool]:
    """Use labelled totals only; multiple values are reported as ambiguous."""
    candidate_values = []
    for line in lines:
        normalized = _normalize(line)
        if not any(
            re.search(rf"(?<!\w){re.escape(_normalize(label))}(?!\w)", normalized)
            for label in _TOTAL_LABELS
        ):
            continue
        values = []
        for match in _MONEY_PATTERN.finditer(line):
            amount = _money_to_cents(match.group(1))
            if amount is not None:
                values.append(amount)
        if len(values) == 1:
            candidate_values.extend(values)
        elif len(values) > 1:
            return None, True

    unique = list(dict.fromkeys(candidate_values))
    return (unique[0] if len(unique) == 1 else None, len(unique) > 1)


def _extract_vendor(lines: list[str]) -> tuple[str | None, bool]:
    explicit_values = []
    for line in lines:
        match = re.match(
            r"^\s*(?:vendor|merchant|payee|fornitore|esercente)\s*[:：-]\s*(.+?)\s*$",
            line,
            flags=re.IGNORECASE,
        )
        if match:
            value = match.group(1).strip()
            if value not in explicit_values:
                explicit_values.append(value)
    if len(explicit_values) == 1:
        return explicit_values[0], False
    if explicit_values:
        return None, True

    candidates = []
    for line in lines[:8]:
        candidate = line.strip()
        if not candidate or _GENERIC_HEADER.fullmatch(candidate):
            continue
        if _DATE_PATTERN.search(candidate) or _MONEY_PATTERN.search(candidate):
            continue
        if re.search(r"\b(?:invoice|fattura|bill|bolletta|receipt|scontrino)\b", candidate, re.I):
            continue
        if len(candidate) <= 100:
            candidates.append(candidate)
    if not candidates:
        return None, False
    return candidates[0], False


def _extract_category(text: str, lines: list[str]) -> tuple[str | None, str | None]:
    categories = {
        entry["category"]: entry["type"] for entry in load_categories()
    }
    explicit = _find_label_value(lines, ("category", "categoria"))
    if explicit:
        category = resolve_category(explicit.strip().lower(), categories)
        if category is not None:
            return category, None

    normalized_text = _normalize(text)
    for service_type, keywords in _SERVICE_KEYWORDS.items():
        if _contains_any(normalized_text, keywords):
            return resolve_category("utilities", categories), service_type
    for category, keywords in _CATEGORY_KEYWORDS.items():
        if _contains_any(normalized_text, keywords):
            return resolve_category(category, categories), None
    return None, None


def detect_document_type(text: str) -> str:
    """Classify a document using explicit invoice, receipt and bill terminology."""
    normalized = _normalize(text)
    for document_type, patterns in _DOCUMENT_TYPE_PATTERNS.items():
        if any(re.search(pattern, normalized) for pattern in patterns):
            return document_type
    return "unknown"


def extract_fields(text: str, document_type: str | None = None) -> dict:
    """Extract conservative, structured document fields without guessing values.

    Dates in DD/MM/YYYY form are interpreted using the Italian/European convention.
    Missing or conflicting values are left unresolved rather than guessed.
    The returned billing period fields retain the names used by Penny's simulation
    data; document identity and source-file metadata belong to the ingestion layer.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    detected_type = document_type or detect_document_type(text)
    if detected_type not in ("bill", "receipt", "invoice", "contract", "unknown"):
        raise ValueError(f"Unsupported document_type: {detected_type}")

    amount_cents, amount_ambiguous = _extract_amount(lines)
    due_date, due_ambiguous = _field_date(lines, _DUE_LABELS)
    issue_date, issue_ambiguous = _field_date(
        lines, _ISSUE_LABELS, excluded=_DUE_LABELS + _PERIOD_LABELS
    )
    if issue_date is None and not issue_ambiguous and detected_type == "receipt":
        unlabeled_dates = []
        for line in lines:
            normalized = _normalize(line)
            if _contains_any(normalized, _DUE_LABELS + _PERIOD_LABELS):
                continue
            unlabeled_dates.extend(_dates(line))
        unique_dates = list(dict.fromkeys(unlabeled_dates))
        if len(unique_dates) == 1:
            issue_date = unique_dates[0]
        elif len(unique_dates) > 1:
            issue_ambiguous = True

    period_candidates = []
    for line in lines:
        if _contains_any(line, _PERIOD_LABELS):
            period_candidates.append(_dates(line))
    period_candidates = [dates for dates in period_candidates if dates]
    period_ambiguous = len(period_candidates) > 1 or any(len(dates) > 2 for dates in period_candidates)
    period_start = period_end = None
    if not period_ambiguous and len(period_candidates) == 1 and len(period_candidates[0]) == 2:
        period_start, period_end = period_candidates[0]
        if period_start > period_end:
            period_start = period_end = None
            period_ambiguous = True

    vendor, vendor_ambiguous = _extract_vendor(lines)
    category, service_type = _extract_category(text, lines)

    missing_fields = []
    ambiguous_fields = []
    required_fields = ["vendor", "amount_cents", "issue_date"]
    if detected_type in ("bill", "invoice"):
        required_fields.append("due_date")
    if detected_type in ("bill", "receipt", "invoice"):
        required_fields.append("category")
    values = {
        "vendor": vendor,
        "amount_cents": amount_cents,
        "issue_date": issue_date,
        "due_date": due_date,
        "category": category,
    }
    ambiguity = {
        "vendor": vendor_ambiguous,
        "amount_cents": amount_ambiguous,
        "issue_date": issue_ambiguous,
        "due_date": due_ambiguous,
        "category": False,
    }
    for field in required_fields:
        if ambiguity[field]:
            ambiguous_fields.append(field)
        elif values[field] is None:
            missing_fields.append(field)
    if detected_type == "unknown":
        missing_fields.append("document_type")
    if period_ambiguous:
        ambiguous_fields.append("billing_period")

    return {
        "document_type": detected_type,
        "vendor": vendor,
        "amount_cents": amount_cents,
        "issue_date": issue_date,
        "due_date": due_date,
        "billing_period_start": period_start,
        "billing_period_end": period_end,
        "service_type": service_type,
        "category": category,
        "needs_confirmation": bool(missing_fields or ambiguous_fields),
        "missing_fields": missing_fields,
        "ambiguous_fields": ambiguous_fields,
    }
