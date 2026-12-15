from __future__ import annotations

from collections.abc import Mapping

_ALIASES = {
    "salary": {"salary", "stipendio"},
    "other_income": {"other_income", "entrate_extra"},
    "housing": {"housing", "casa"},
    "utilities": {"utilities", "utenze"},
    "groceries": {"groceries", "alimentari"},
    "transport": {"transport", "trasporti"},
    "health": {"health", "salute"},
    "subscriptions": {"subscriptions", "abbonamenti"},
    "leisure": {"leisure", "tempo_libero"},
    "shopping": {"shopping", "acquisti"},
    "other": {"other", "altro"},
}

def resolve_category(category: str, categories: Mapping[str, str]) -> str | None:
    """Resolve an English or shared Italian alias to a code enabled by the profile."""
    # Return the configured spelling, not the alias spelling supplied by OCR.
    aliases = _ALIASES.get(category.casefold(), {category.casefold()})
    for available in categories:
        if available.casefold() in aliases:
            return available
    return None
