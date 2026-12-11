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
