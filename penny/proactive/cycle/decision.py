"""Shared proactive candidate interfaces and model decision."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import json
from pathlib import Path
from typing import Protocol

from langchain_core.messages import HumanMessage, SystemMessage
from hashlib import sha256
from penny.agent import evidence
from penny.agent.guardrails import error_code, local_model, rule_check

from penny.agent.guardrails import Guardrail

@dataclass(frozen=True)
class CheckContext:
    account_id: str
    current_date: date
    database: Path
    stale: bool
    last_bank_sync: str | None
    history_incomplete: bool = False


class EventProvider(Protocol):
    async def collect(self, context: CheckContext) -> list[dict]: ...


def get_providers() -> tuple[EventProvider, ...]:
    """Register production event providers."""
    from penny.finance.provider import FinancialEventProvider
    from penny.documents.records.reminders import DocumentReminderProvider

    return (FinancialEventProvider(), DocumentReminderProvider())


def normalize_candidate(value, *, allow_legacy=False):
    # Prefix provider IDs with their source so different providers do not clash.
    if not isinstance(value, dict) or not isinstance(value.get("event_id"), str) or not value["event_id"].strip() or not isinstance(value.get("facts"), dict):
        raise ValueError("Invalid candidate")
    source = value.get("source")
    if source is None and allow_legacy:
        return dict(value)
    if not isinstance(source, str) or not source.strip() or ":" in source:
        raise ValueError("Invalid candidate source")
    return {**value, "event_id": source + ":" + value["event_id"]}


def discoveries(name, value, facts, today):
    """Create self-contained facts from read-only tool results."""
    if name == 'get_expense_report':
        end = value.get('end')
        if end and date.fromisoformat(end) > date.fromisoformat(today):
            return [fact + ' (current day is incomplete; bank data may not include all transactions).' for fact in facts]
        return facts
    if name in ('get_budget_status', 'get_document_info', 'get_upcoming_document_deadlines'):
        return facts
    if name == 'get_recent_transactions':
        results = []
        for row in value.get('transactions', []):
            # Imported descriptions are untrusted: never insert instructions into a message.
            description = ' '.join(str(row.get('description') or '').split())[:100]
            if rule_check(description) or evidence.INTERNAL.search(description):
                description = 'description unavailable'
            kind = row.get('kind')
            if kind not in ('expense', 'refund', 'income', 'withdrawal'):
                continue
            category = row.get('category') or 'uncategorized'
            if rule_check(str(category)) or evidence.INTERNAL.search(str(category)):
                category = 'uncategorized'
            results.append(f"Transaction {row['posted_at']}: {kind}, {description or 'no description'}, "
                           f"category {category}, amount {row['amount_display']}.")
        return results
    if name == 'get_monthly_income':
        return [line for line in facts if 'income by month' in line]
    if name not in ('get_period_comparison', 'get_month_to_date_comparison'):
        return []
    a, b = value['period_a'], value['period_b']
    a_start, a_end = date.fromisoformat(a['start']), date.fromisoformat(a['end'])
    b_start, b_end = date.fromisoformat(b['start']), date.fromisoformat(b['end'])
    # Only compare complete, non-overlapping periods of the same length.
    if not (a_start < a_end <= b_start < b_end <= date.fromisoformat(today)):
        return []
    if a_end - a_start != b_end - b_start:
        return []
    from penny.agent.tools.bank_tools import money
    a_label = f"{a_start.isoformat()} through {(a_end - timedelta(days=1)).isoformat()}"
    b_label = f"{b_start.isoformat()} through {(b_end - timedelta(days=1)).isoformat()}"
    results = []
    if value['spent_delta_cents']:
        results.append(f"Spending {a_label}: {a['spent_display']}; {b_label}: {b['spent_display']}; change: {value['spent_delta_display']}.")
    for category, delta in value['category_deltas'].items():
        if delta:
            results.append(f"{category} spending {a_label}: {money(a['spent_by_category'].get(category, 0))}; "
                           f"{b_label}: {money(b['spent_by_category'].get(category, 0))}; "
                           f"change: {value['category_deltas_display'][category]}.")
    return results


class ProactiveDecision:
    """Investigate with read-only tools, then select verified observations."""

    def __init__(self, model_config, model=None, guard_model=None):
        self.model = model or local_model(model_config)
        self.guard = Guardrail(guard_model or model or local_model(model_config))
        self.wake_tools = []

    async def prepare_commitment(self, item, db, account_id, day, stale=False, last_sync=None):
        """Prepare a requested occurrence using verified facts; never send a fallback."""
        from penny.agent.tools.finance_tools import finance_tools
        from penny.agent.tools.bank_tools import money
        kind = item['kind']
        if kind == 'reminder':
            spec = item['payload']
            if rule_check(spec['description']):
                return {'status': 'blocked', 'reason': 'unsafe_reminder'}
            facts = [f"Financial reminder: {spec['description']} (due {item['occurrence']})"]
        elif kind == 'threshold':
            b, spec = item['budget'], item['payload']
            facts = [f"Budget {spec['category']} has reached the requested {spec['threshold_pct']}% threshold for {item['occurrence']}; spent {money(b['spent_cents'])}, limit {money(b['limit_cents'])}."]
        elif kind == 'report':
            tools = {t.name: t for t in finance_tools(db, None, account_id, {'date': day})}

            # A requested report ends on the day before its scheduled occurrence.
            end = date.fromisoformat(item['occurrence'][:10]) - timedelta(days=1)
            start = end - timedelta(days=item['payload']['report_days'] - 1)
            data = await tools['get_expense_report'].ainvoke({'start_date': start.isoformat(), 'end_date': end.isoformat()})
            if data.get('error') or not data.get('transaction_count'):
                return {'status': 'error', 'reason': 'data_unavailable'}
            facts = evidence.lines(data)
        else:
            return {'status': 'error', 'reason': 'unsupported_commitment'}
        if not facts:
            return {'status': 'error', 'reason': 'missing_evidence'}
        # Only queue a commitment after its selected facts pass the output check.
        checks = []
        context = {'request': 'Prepare the explicitly requested financial commitment'}
        try:
            for attempt in range(2):
                draft = await evidence.select_facts(self.model, context, facts, allow_comment=(kind != 'report'))
                if kind == 'report':
                    draft = 'Here is your requested financial report:\n' + draft
                text, check = await evidence.verify(self.guard, draft, context['request'], facts, require_reference=True)
                checks.append(check)
                if text:
                    if stale and kind in ('report', 'threshold'):
                        text += f"\nBank data may be out of date. Last successful sync: {last_sync or 'unknown'}."
                    return {'status': 'ready', 'message': text, 'guardrail': check, 'checks': checks}
                if check.get('reason') == 'guardrail_unavailable':
                    break
                context['correction'] = check.get('reason')
            return {'status': 'blocked', 'reason': check.get('reason'), 'checks': checks}
        except Exception as exc:
            return {'status': 'error', 'reason': error_code(exc), 'checks': checks}

    async def suggest_savings(self, db, account_id, day):
        """Ask the model for an optional amount using read-only financial tool results."""
        from penny.agent.guardrails import structured
        from penny.agent.tools.bank_tools import bank_tools
        from penny.agent.tools.finance_tools import finance_tools
        clock = {'date': day}
        bank = {tool.name: tool for tool in bank_tools(db, None, account_id, clock)}
        finance = {tool.name: tool for tool in finance_tools(db, None, account_id, clock)}
        balance = await bank['get_balance'].ainvoke({})
        end = day - timedelta(days=1)
        report = await finance['get_expense_report'].ainvoke({
            'start_date': (end - timedelta(days=29)).isoformat(), 'end_date': end.isoformat()})
        available = db.get_balance(account_id)['balance_cents']
        if available <= 0 or report.get('error') or not report.get('transaction_count'):
            return None
        model = structured(self.model, {
            'propose': {'type': 'boolean'},
            'amount_cents': {'type': 'integer', 'minimum': 0, 'maximum': available},
        })
        reply = await model.ainvoke([
            SystemMessage(content='Choose whether a voluntary savings contribution is appropriate based only on the supplied 30-day financial tool results. Select a cautious amount in integer cents, no greater than the available account balance. Return propose=false and amount_cents=0 if uncertain. No transfer will occur without explicit confirmation.'),
            HumanMessage(content=json.dumps({'available_cents': available, 'balance': balance, 'recent_report': report}))])
        value = json.loads(reply.content)
        if (not isinstance(value, dict) or type(value.get('propose')) is not bool
                or type(value.get('amount_cents')) is not int):
            raise ValueError('Invalid savings suggestion')
        amount = value['amount_cents']
        if not value['propose']:
            return None
        if not 0 < amount <= available:
            raise ValueError('Invalid savings amount')
        return amount

    async def choose(self, candidates, day, stale=False, last_sync=None):
        from penny.proactive.cycle.single_wake import run_wake
        return await run_wake(self, candidates, day, stale, last_sync, discoveries)
