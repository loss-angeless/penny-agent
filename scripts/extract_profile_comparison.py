"""Compare the synthetic profiles' bank history, not simulation outcomes.

Reads profile_A.csv and profile_B.csv from simulation/datasets by default. The
default period is the historical interval in profiles_manifest.json. Writes a
JSON comparison; it does not generate charts or measure agent performance.
Cash expenses are not in these bank CSVs.

Example, from the project root:
    python scripts/extract_profile_comparison.py

Income is the sum of income rows; net bank spending is the negative sum of
expense and refund rows. Withdrawals are excluded to avoid counting cash
withdrawals as spending. Dates use a start-inclusive, end-exclusive interval.
"""

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "simulation" / "datasets"
ASSETS = ROOT / "docs" / "raw" / "report" / "assets"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def months_between(start, end):
    year, month = start.year, start.month
    result = []
    while date(year, month, 1) < end:
        result.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return result


def read_history(path, profile, start, end):
    income, spending = defaultdict(int), defaultdict(int)
    counts = defaultdict(int)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["account_id"] != profile:
                raise ValueError(f"{path}: account does not match profile {profile}")
            posted = date.fromisoformat(row["posted_at"])
            if not start <= posted < end:
                continue
            month, kind, amount = posted.strftime("%Y-%m"), row["kind"], int(row["amount_cents"])
            if row["currency"] != "EUR" or row["source"] != "mock_bank":
                raise ValueError(f"{path}: expected EUR mock-bank transactions")
            counts[kind] += 1
            if kind == "income":
                income[month] += amount
            elif kind in ("expense", "refund"):
                spending[month] -= amount
            elif kind != "withdrawal":
                raise ValueError(f"{path}: unexpected transaction kind {kind!r}")
    if not counts:
        raise ValueError(f"{path}: no transactions in the selected interval")
    return income, spending, dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile-a", type=Path, default=DATA / "profiles" / "profile_A.csv")
    parser.add_argument("--profile-b", type=Path, default=DATA / "profiles" / "profile_B.csv")
    parser.add_argument("--manifest", type=Path, default=DATA / "profiles" / "profiles_manifest.json")
    parser.add_argument("--output", type=Path, default=ASSETS / "profile_monthly.json")
    args = parser.parse_args()
    sources = [args.profile_a.resolve(), args.profile_b.resolve(), args.manifest.resolve()]
    target = args.output.resolve()
    if target in sources:
        parser.error("output cannot overwrite an input file")
    if target.is_relative_to(DATA.resolve()):
        parser.error("outputs must not be written into simulation/datasets")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    start = date.fromisoformat(manifest["history_period"]["start"])
    end = date.fromisoformat(manifest["history_period"]["end_exclusive"])
    if end <= start:
        parser.error("history period must have a positive duration")
    months = months_between(start, end)
    histories = {profile: read_history(path, profile, start, end)
                 for profile, path in (("A", args.profile_a), ("B", args.profile_b))}
    comparison = {
        "scope": "synthetic bank history, not agent results; cash expenses excluded",
        "start_inclusive": start.isoformat(), "end_exclusive": end.isoformat(),
        "units": "EUR cents",
        "definitions": {"income": "sum of income transactions",
                        "net_bank_spending": "negative sum of expense and refund transactions; withdrawals excluded"},
        "sources": {"manifest": {"path": str(args.manifest), "sha256": sha256(args.manifest)},
                    **{profile: {"path": str(path), "sha256": sha256(path)}
                       for profile, path in (("A", args.profile_a), ("B", args.profile_b))}},
        "months": [{"month": month, "profiles": {
            profile: {"income_cents": data[0][month], "net_bank_spending_cents": data[1][month]}
            for profile, data in histories.items()}} for month in months],
        "transaction_counts": {profile: data[2] for profile, data in histories.items()},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(comparison, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Compared {len(months)} months ({start} inclusive to {end} exclusive).")
    print(f"Comparison: {args.output}")


if __name__ == "__main__":
    main()
