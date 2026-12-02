-- Penny - shared SQLite baseline schema v1.0
-- Execute PRAGMA foreign_keys = ON on EVERY SQLite connection.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS profiles (
    profile_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    employment_type TEXT NOT NULL,
    expected_monthly_income_cents INTEGER
);

CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES profiles(profile_id),
    opening_balance_cents INTEGER NOT NULL,
    currency TEXT NOT NULL DEFAULT 'EUR' CHECK(currency = 'EUR'),
    UNIQUE(profile_id)
);

CREATE TABLE IF NOT EXISTS categories (
    category TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    type TEXT NOT NULL CHECK(type IN ('income', 'expense'))
);

CREATE TABLE IF NOT EXISTS transactions (
    transaction_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(account_id),
    posted_at TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK(amount_cents != 0),
    currency TEXT NOT NULL DEFAULT 'EUR' CHECK(currency = 'EUR'),
    description TEXT NOT NULL,
    merchant TEXT,
    category TEXT NOT NULL REFERENCES categories(category),
    kind TEXT NOT NULL CHECK(kind IN ('income','expense','refund')),
    source TEXT NOT NULL CHECK(source IN ('mock_bank','csv','json','manual')),
    external_id TEXT,
    CHECK((kind = 'expense' AND amount_cents < 0) OR (kind IN ('income','refund') AND amount_cents > 0)),
    UNIQUE(account_id, external_id)
);
CREATE INDEX IF NOT EXISTS idx_transactions_account_date ON transactions(account_id, posted_at);
CREATE INDEX IF NOT EXISTS idx_transactions_category ON transactions(category);

CREATE TABLE IF NOT EXISTS settings (
    profile_id TEXT PRIMARY KEY REFERENCES profiles(profile_id),
    telegram_chat_id TEXT,
    report_frequency_days INTEGER NOT NULL DEFAULT 7 CHECK(report_frequency_days > 0),
    warning_threshold_pct INTEGER NOT NULL DEFAULT 80 CHECK(warning_threshold_pct BETWEEN 1 AND 100),
    critical_threshold_pct INTEGER NOT NULL DEFAULT 100 CHECK(critical_threshold_pct BETWEEN 1 AND 100),
    notifications_enabled INTEGER NOT NULL DEFAULT 1 CHECK(notifications_enabled IN (0,1)),
    CHECK(warning_threshold_pct < critical_threshold_pct)
);

CREATE TABLE IF NOT EXISTS budgets (
    budget_id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES profiles(profile_id),
    month TEXT NOT NULL,
    category TEXT NOT NULL REFERENCES categories(category),
    limit_cents INTEGER NOT NULL CHECK(limit_cents >= 0),
    UNIQUE(profile_id, month, category)
);

CREATE TABLE IF NOT EXISTS savings_goals (
    goal_id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES profiles(profile_id),
    name TEXT NOT NULL,
    target_cents INTEGER NOT NULL CHECK(target_cents > 0),
    deadline TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS savings_contributions (
    contribution_id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL REFERENCES savings_goals(goal_id),
    date TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK(amount_cents > 0)
);

CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES profiles(profile_id),
    document_type TEXT NOT NULL CHECK(document_type IN ('bill','receipt','invoice','contract','unknown')),
    service_type TEXT,
    vendor TEXT,
    amount_cents INTEGER CHECK(amount_cents IS NULL OR amount_cents >= 0),
    issue_date TEXT,
    due_date TEXT,
    category TEXT REFERENCES categories(category),
    file_path TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    linked_transaction_id TEXT REFERENCES transactions(transaction_id),
    status TEXT NOT NULL CHECK(status IN ('pending_review','confirmed','rejected')),
    UNIQUE(profile_id, file_sha256)
);
CREATE INDEX IF NOT EXISTS idx_documents_type_date ON documents(profile_id, document_type, service_type, issue_date);

CREATE TABLE IF NOT EXISTS document_fields (
    field_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    field_name TEXT NOT NULL,
    field_value TEXT,
    confidence REAL CHECK(confidence IS NULL OR (confidence BETWEEN 0.0 AND 1.0))
);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES profiles(profile_id),
    event_key TEXT NOT NULL,
    type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    sent_at TEXT,
    UNIQUE(profile_id, event_key)
);

CREATE TABLE IF NOT EXISTS import_batches (
    batch_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(account_id),
    channel TEXT NOT NULL CHECK(channel IN ('mock_bank','csv','json')),
    file_sha256 TEXT,
    imported_at TEXT NOT NULL,
    status TEXT NOT NULL
);
