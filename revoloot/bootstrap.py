"""Create a mock bank from a synthetic profile and a CSV/JSON history."""
import argparse
from datetime import date
import json
import os
from pathlib import Path

from penny.bank.ingestion import read_transactions
from revoloot.store import MockBankStore


def create_bank(database: Path, profile_file: Path, history_file: Path, as_of: date):
    """Create a new bank database without overwriting an existing file."""
    profile = json.loads(profile_file.read_text(encoding="utf-8"))
    history, _ = read_transactions(history_file)
    account = profile["account"]

    database.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation keeps an existing bank database safe.
    descriptor = os.open(database, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)

    try:
        bank = MockBankStore(database)
        try:
            bank.initialize(account, as_of)
            return bank.add_transactions(account["account_id"], history)
        finally:
            bank.close()
    except Exception:
        # This file was created by this call, never an existing database.
        database.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--history", required=True, type=Path)
    parser.add_argument("--as-of", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    print(create_bank(args.database, args.profile, args.history, args.as_of))


if __name__ == "__main__":
    main()
