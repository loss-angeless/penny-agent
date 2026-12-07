from __future__ import annotations

import re
import unicodedata
from typing import Any, Mapping, TypedDict

from penny.storage.contracts import load_categories
from penny.documents.category_vocab import resolve_category


class ClassificationResult(TypedDict):
    category: str
    needs_review: bool


_KEYWORD_RULES = {
    "salary": ("salary", "paycheck", "stipend", "stipendio"),
    "other_income": ("interest income", "cashback", "other income"),
    "housing": ("rent", "affitto"),
    "utilities": (
        "electricity bill", "electric bill", "water bill", "utility bill",
        "bolletta luce", "bolletta gas", "bolletta acqua",
    ),
    "groceries": ("grocery", "groceries", "supermarket", "supermercato", "alimentari", "spesa"),
    "transport": (
        "fuel", "gasoline", "petrol", "benzina", "bus", "metro", "train",
        "treno", "taxi", "parking", "transit",
    ),
    "health": ("pharmacy", "farmacia", "medicine", "medical", "clinic", "hospital"),
    "subscriptions": ("subscription", "abbonamento", "netflix", "spotify"),
    "leisure": ("cinema", "restaurant", "ristorante", "trattoria", "pizzeria", "concert"),
    "shopping": ("clothing", "clothes", "abbigliamento", "bookshop", "electronics"),
}


def _normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _contains_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text) is not None


def _category_types() -> dict[str, str]:
    return {entry["category"]: entry["type"] for entry in load_categories()}


def classify_transaction(
    description: str,
    merchant: str | None,
    known_rules: Mapping[str, str] | None = None,
) -> ClassificationResult:
    """Classify a transaction using exact merchant rules, then keywords.

    Unmatched or conflicting keyword evidence is assigned to the shared `other`
    category and flagged for review rather than guessed.
    """
    category_types = _category_types()
    rules = known_rules or {}
    normalized_merchant = _normalize(merchant or "")
    for known_merchant, category in rules.items():
        resolved_category = resolve_category(category, category_types)
        if resolved_category is None:
            raise ValueError(f"Unknown category in merchant rules: {category}")
        if normalized_merchant and normalized_merchant == _normalize(known_merchant):
            return {"category": resolved_category, "needs_review": False}

    text = _normalize(f"{merchant or ''} {description or ''}")
    matched_categories = {
        category
        for category, phrases in _KEYWORD_RULES.items()
        if any(_contains_phrase(text, _normalize(phrase)) for phrase in phrases)
    }
    if len(matched_categories) == 1:
        category = resolve_category(matched_categories.pop(), category_types)
        if category is not None:
            return {"category": category, "needs_review": False}
    other = resolve_category("other", category_types)
    if other is None:
        raise ValueError("Shared category vocabulary does not contain 'other'")
    return {"category": other, "needs_review": True}


def correct_transaction_category(
    transaction: Mapping[str, Any],
    category: str,
) -> dict[str, Any]:
    """Return a copy with only its category corrected."""
    category_types = _category_types()
    resolved_category = resolve_category(category, category_types)
    if resolved_category is None:
        raise ValueError(f"Unknown category: {category}")

    kind = transaction.get("kind")
    expected_type = None
    if kind == "income":
        expected_type = "income"
    elif kind in ("expense", "refund"):
        expected_type = "expense"
    if expected_type and category_types[resolved_category] != expected_type:
        raise ValueError(f"Category '{category}' is invalid for transaction kind '{kind}'")

    corrected = dict(transaction)
    corrected["category"] = resolved_category
    return corrected
