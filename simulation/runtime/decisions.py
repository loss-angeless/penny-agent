"""Deterministic stand-ins for the language model, for repeatable scheduler and accounting runs.

`ScriptedDecision` replaces `ProactiveDecision` when a run uses `--decisions scripted`: at
each wake with candidates it selects all of them and writes one factual message from
their facts. It never stays silent and never reads the wording of a real model, so a
scripted run checks the scheduler (candidates, deduplication, combination, delivery,
pause, reminders), not the quality of Penny's decisions.

`UnavailableDecision` raises like a model that cannot be reached; the runner uses it on
`model_outage` days to check the reminder fallback.
"""
from __future__ import annotations

import json


class ScriptedDecision:
    async def prepare_commitment(self, item, db, account_id, day, stale=False, last_sync=None):
        """Reproducible test double: never claim that a real model prepared this."""
        if item['kind'] == 'reminder':
            message = 'Financial reminder: ' + item['payload']['description']
        elif item['kind'] == 'threshold':
            message = f"Requested budget threshold: {item['payload']['category']} {item['payload']['threshold_pct']}%"
        else:
            from datetime import date, timedelta
            from penny.finance.calculations import compute_expense_report
            end = date.fromisoformat(item['occurrence'][:10])
            start = end - timedelta(days=item['payload']['report_days'])
            data = compute_expense_report(db.get_transactions(account_id, start.isoformat(), end.isoformat()), start.isoformat(), end.isoformat())
            if not data['transaction_count']:
                return {'status': 'error', 'reason': 'data_unavailable'}
            message = f"Scripted report {start} through {end - timedelta(days=1)}: spending {data['spent_cents'] / 100:.2f} EUR"
        return {'status': 'ready', 'message': message}

    async def suggest_savings(self, db, account_id, day):
        """Fixed synthetic proposal for scheduler tests; never a model decision."""
        available = db.get_balance(account_id)['balance_cents']
        return min(500, available) if available > 0 else None

    async def choose(self, candidates, day, stale=False, last_sync=None):
        if not candidates:
            return {"status": "skipped"}
        ids = [item["event_id"] for item in candidates]
        lines = [f"- {item['event_id']}: {json.dumps(item.get('facts', {}), ensure_ascii=False, sort_keys=True)[:200]}"
                 for item in candidates]
        return {"status": "ready", "event_ids": ids, "message": "Scripted proactive message\n" + "\n".join(lines)}


class UnavailableDecision:
    model = None  # like a configured model, so the engine asks it even when only reminders are due

    async def choose(self, candidates, day, stale=False, last_sync=None):
        raise ConnectionError("Simulated model outage")

    async def prepare_commitment(self, *args):
        raise ConnectionError("Simulated model outage")
