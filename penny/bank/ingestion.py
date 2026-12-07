"""Read canonical files. Rows are validated by the database."""
import csv
import json
from pathlib import Path

def read_transactions(path):
    path = Path(path)
    if path.suffix.lower() == ".json":
        with path.open(encoding="utf-8") as f:
            rows = json.load(f)
        if not isinstance(rows, list):
            raise ValueError("JSON must contain an array")
        return rows, "json"
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if len(reader.fieldnames or []) != len(set(reader.fieldnames or [])):
                raise ValueError("Duplicate CSV headers")
            rows = list(reader)
        for row in rows:
            row["amount_cents"] = int(row["amount_cents"])
            for key in ("merchant", "external_id"):
                row[key] = row[key] or None
            if row.get('kind') == 'withdrawal' and not row.get('category'):
                row['category'] = None
        return rows, "csv"
    raise ValueError("Supported formats: CSV or JSON")
