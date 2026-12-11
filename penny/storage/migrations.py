"""Small, idempotent SQLite compatibility migrations."""


def migrate_document_payment_status(connection):
    table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='documents'"
    ).fetchone()
    if table is None:
        return

    columns = {row["name"] for row in connection.execute("PRAGMA table_info(documents)")}
    if "payment_status" not in columns:
        with connection:
            connection.execute(
                "ALTER TABLE documents ADD COLUMN payment_status TEXT NOT NULL "
                "DEFAULT 'unknown' CHECK(payment_status IN ('unknown','unpaid','paid'))"
            )
