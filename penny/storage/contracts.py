"""Penny v2.0 proposal: shared data types and basic validation.

Use these names and structures in independent prototypes.
Validation is intentionally simple and has no external dependencies.
Python >=3.11.
"""
from __future__ import annotations

from datetime import date
import json
from importlib.resources import files
import re
from typing import Any, Literal, Mapping, TypedDict


Kind = Literal["income", "expense", "refund", "withdrawal"]
Source = Literal["mock_bank", "csv", "json", "manual"]
DocumentType = Literal["bill", "receipt", "invoice", "contract", "unknown"]
DocumentStatus = Literal["pending_review", "confirmed", "rejected"]
DocumentPaymentStatus = Literal["unknown", "unpaid", "paid"]


class Transaction(TypedDict):
    transaction_id: str
    account_id: str
    posted_at: str              # YYYY-MM-DD
    amount_cents: int           # expense negative; income/refund positive
    currency: str               # EUR in MVP
    description: str
    merchant: str | None
    category: str | None
    kind: Kind
    source: Source
    external_id: str | None


class Profile(TypedDict):
    profile_id: str
    name: str
    employment_type: str
    expected_monthly_income_cents: int | None


class Account(TypedDict):
    account_id: str
    profile_id: str
    opening_balance_cents: int
    currency: str


class Settings(TypedDict):
    profile_id: str
    telegram_chat_id: str | None
    report_frequency_days: int
    warning_threshold_pct: int
    critical_threshold_pct: int
    notifications_enabled: bool


class Budget(TypedDict):
    budget_id: str
    profile_id: str
    month: str                # YYYY-MM
    category: str
    limit_cents: int


class Document(TypedDict):
    document_id: str
    profile_id: str
    document_type: DocumentType
    service_type: str | None
    vendor: str | None
    amount_cents: int | None       # positive document amount, NOT a ledger movement
    issue_date: str | None
    due_date: str | None
    category: str | None
    file_path: str
    file_sha256: str
    linked_transaction_id: str | None
    status: DocumentStatus
    payment_status: DocumentPaymentStatus


def load_categories() -> list[dict[str, str]]:
    """Read the category vocabulary shared with the mock bank."""
    resource = files("penny.resources").joinpath("categories.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def _category_types() -> dict[str, str]:
    return {entry["category"]: entry["type"] for entry in load_categories()}


def _must_be_int(value: Any, label: str) -> None:
    if type(value) is not int:
        raise ValueError(f"{label}: expected an integer (not float or bool)")


def _valid_date(value: str, label: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{label}: must be YYYY-MM-DD")
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError as exc:
        raise ValueError(f"{label}: must be valid YYYY-MM-DD") from exc


def _require_keys(value: Mapping[str, Any], keys: frozenset[str], label: str) -> None:
    missing = keys.difference(value)
    extra = set(value).difference(keys)
    if missing or extra:
        raise ValueError(f"{label}: missing keys={sorted(missing)}, unexpected keys={sorted(extra)}")


def validate_transaction(value: Mapping[str, Any]) -> Transaction:
    """Validate and copy one canonical transaction row."""
    _require_keys(value, Transaction.__required_keys__, "transaction")
    for key in ("transaction_id", "account_id", "description"):
        if not isinstance(value[key], str) or not value[key].strip():
            raise ValueError(f"{key}: must be a non-empty string")
    _must_be_int(value["amount_cents"], "amount_cents")
    if value["amount_cents"] == 0:
        raise ValueError("amount_cents must not be zero")
    _valid_date(value["posted_at"], "posted_at")
    if value["currency"] != "EUR":
        raise ValueError("currency must be EUR")
    if value["kind"] not in ("income", "expense", "refund", "withdrawal"):
        raise ValueError("invalid transaction kind")
    if (value["kind"] in ("expense", "withdrawal")) != (value["amount_cents"] < 0):
        raise ValueError("expense/withdrawal must be negative; income/refund must be positive")
    if value["source"] not in ("mock_bank", "csv", "json", "manual"):
        raise ValueError("invalid transaction source")
    for key in ("merchant", "external_id"):
        if value[key] is not None and not isinstance(value[key], str):
            raise ValueError(f"{key}: must be a string or null")
    category_types = _category_types()
    category = value["category"]
    if value["kind"] == "withdrawal":
        if category is not None or value["source"] != "mock_bank":
            raise ValueError("withdrawals must be uncategorized bank transactions")
        return dict(value)  # type: ignore[return-value]
    if category not in category_types:
        raise ValueError(f"unknown category: {category}")
    if value["kind"] == "income" and category_types[category] != "income":
        raise ValueError("income must use an income category")
    if value["kind"] in ("expense", "refund") and category_types[category] != "expense":
        raise ValueError("expense/refund must use an expense category")
    return dict(value)  # type: ignore[return-value]


def validate_document(value: Mapping[str, Any]) -> Document:
    """Validate one extracted-document record (file existence checked by ingestion)."""
    value = dict(value)
    value.setdefault("payment_status", "unknown")
    _require_keys(value, Document.__required_keys__, "document")
    for key in ("document_id", "profile_id", "file_path"):
        if not isinstance(value[key], str) or not value[key].strip():
            raise ValueError(f"{key}: must be a non-empty string")
    if value["document_type"] not in ("bill", "receipt", "invoice", "contract", "unknown"):
        raise ValueError("invalid document type")
    if value["status"] not in ("pending_review", "confirmed", "rejected"):
        raise ValueError("invalid document status")
    if value["payment_status"] not in ("unknown", "unpaid", "paid"):
        raise ValueError("invalid document payment status")
    if not isinstance(value["file_sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", value["file_sha256"]):
        raise ValueError("file_sha256: expected 64 lowercase hexadecimal characters")
    for key in ("service_type", "vendor", "linked_transaction_id"):
        if value[key] is not None and not isinstance(value[key], str):
            raise ValueError(f"{key}: must be a string or null")
    for key in ("issue_date", "due_date"):
        if value[key] is not None:
            _valid_date(value[key], key)
    if value["amount_cents"] is not None:
        _must_be_int(value["amount_cents"], "document amount_cents")
        if value["amount_cents"] < 0:
            raise ValueError("a document amount must not be negative")
    if value["category"] is not None and value["category"] not in _category_types():
        raise ValueError("unknown document category")
    return dict(value)  # type: ignore[return-value]


def validate_budget(value: Mapping[str, Any]) -> Budget:
    _require_keys(value, Budget.__required_keys__, "budget")
    if not isinstance(value["month"], str) or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value["month"]):
        raise ValueError("month must be YYYY-MM")
    _must_be_int(value["limit_cents"], "limit_cents")
    if value["limit_cents"] < 0:
        raise ValueError("limit_cents cannot be negative")
    if _category_types().get(value["category"]) != "expense":
        raise ValueError("budgets must use an expense category")
    return dict(value)  # type: ignore[return-value]
