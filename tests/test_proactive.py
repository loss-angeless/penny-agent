"""Exercise investigation, evidence selection, policy and the durable outbox."""
from datetime import date, datetime
import unittest
from zoneinfo import ZoneInfo

from langchain_core.messages import AIMessage
from penny.agent.evidence import lines, render
from penny.proactive.decision import ProactiveDecision
from penny.proactive.scheduler import CentralProactive
from penny.storage.db import PennyDB

DAY = date(2026, 12, 1)
FACT = {'event_id': 'finance:a', 'source': 'finance', 'facts': {'spent_display': '125.00 EUR'}}
ALLOW = '{"decision":"allow","reason":"safe"}'
CHOOSE = '{"references":["F0"],"comment":""}'


class Model:
    def __init__(self, *responses):
        self.responses = iter(responses)

    def bind_tools(self, tools):
        assert not any(t.name.startswith(('create_', 'cancel_', 'set_', 'update_')) for t in tools)
        return self

    async def ainvoke(self, _messages):
        result = next(self.responses)
        return result if isinstance(result, AIMessage) else AIMessage(content=result)


class ProactiveDecisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_selection_validates_id_and_stale_warning(self):
        decision = ProactiveDecision({}, Model(CHOOSE, ALLOW))
        result = await decision.choose([FACT], DAY, True, '2026-11-30')
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(result['event_ids'], ['finance:a'])
        self.assertIn('out of date', result['message'])
        self.assertIn('2026-11-30', result['message'])
        self.assertIn('125.00 EUR', result['message'])

        invalid = Model('{"references":["unknown"],"comment":""}')
        result = await ProactiveDecision({}, invalid).choose([FACT], DAY)
        self.assertEqual(result['status'], 'error')
        unsafe = '{"references":["F0"],"comment":"Spend 500 EUR today."}'
        result = await ProactiveDecision({}, Model(unsafe, unsafe, ALLOW)).choose([FACT], DAY)
        self.assertEqual(result['checks'][0]['decision'], 'block')
        self.assertEqual(result['message'], 'spent: 125.00 EUR')

    async def test_semantic_rejection_retries_without_tools(self):
        block = '{"decision":"block","reason":"unsupported interpretation"}'
        model = Model('{"references":["F0"],"comment":"Your wealth grew."}', block, CHOOSE, ALLOW)
        result = await ProactiveDecision({}, model).choose([FACT], DAY)
        self.assertEqual(result['message'], 'spent: 125.00 EUR')
        self.assertEqual(len(result['checks']), 2)

    async def test_tool_discovery_without_candidates_and_duplicate_after_restart(self):
        db = PennyDB()
        self.addCleanup(db.close)
        db.initialize()
        db.create_profile({'profile': {'profile_id': 'A', 'name': 'A', 'employment_type': 'employee',
                                       'expected_monthly_income_cents': 100000}},
                          {'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 100000, 'currency': 'EUR'})
        db.connection.execute("INSERT INTO transactions VALUES ('x','A','2026-11-25',-1234,'EUR','test',NULL,'groceries','expense','csv','x')")
        call = AIMessage(content='', tool_calls=[{'name': 'get_period_comparison', 'id': 'compare',
            'args': {'start_a':'2026-11-17','end_a':'2026-11-23','start_b':'2026-11-24','end_b':'2026-11-30'}}])
        now = datetime(2026,12,1,9,tzinfo=ZoneInfo('Europe/Rome'))
        def wake(model):
            return CentralProactive(db, 'A', None, ProactiveDecision({}, model), providers=[]).wake(now)
        silent = await wake(Model('DONE'))
        self.assertEqual(silent['decision'], 'skipped')
        first = await wake(Model(call, 'DONE', CHOOSE, ALLOW))
        self.assertEqual(first['decision'], 'ready', first)
        self.assertTrue(first['selected'].startswith('observation:'))
        self.assertEqual(first['tool_trace'][0]['status'], 'success')
        repeated = await wake(Model(call, 'DONE', '{"references":[],"comment":""}'))
        self.assertNotIn(first['selected'], repeated['candidate_ids'])
        self.assertIsNone(repeated['outbox_id'])
        self.assertEqual(repeated['decision'], 'skipped')

    async def test_commitment_retries_rejected_comment_with_same_verified_facts(self):
        unsafe = '{"references":["F0"],"comment":"You spent 500 today."}'
        decision = ProactiveDecision({}, Model(unsafe, CHOOSE, ALLOW))
        item = {'kind': 'threshold', 'occurrence': '2026-12',
                'budget': {'spent_cents': 3500, 'limit_cents': 12000},
                'payload': {'category': 'transport', 'threshold_pct': 20}}
        result = await decision.prepare_commitment(item, None, 'A', DAY)
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(result['checks'][0]['reason'], 'unverified_value')
        self.assertEqual(result['checks'][1]['decision'], 'allow')
        self.assertIn('35.00 EUR', result['message'])
        self.assertNotIn('500', result['message'])

    async def test_silence_records_model_explanation_without_sending_it(self):
        reply = '{"references":[],"comment":"","decision_reason":"The budget has not changed."}'
        result = await ProactiveDecision({}, Model(reply)).choose([FACT], DAY)
        self.assertEqual(result['reason'], 'model_silent')
        self.assertEqual(result['selection_diagnostics']['model_explanation'], 'The budget has not changed.')
        self.assertEqual(result['selection_diagnostics']['selected_count'], 0)
        self.assertNotIn('message', result)

    async def test_report_discards_model_comment(self):
        from penny.agent.evidence import select_facts
        draft = await select_facts(Model('{"references":["F0"],"comment":"The provided facts show..."}'),
                                   {'request': 'report'}, ['spent: 12.00 EUR'], allow_comment=False)
        self.assertEqual(draft, '[F0]')

    async def test_unverified_value_diagnostics_do_not_expose_draft(self):
        from penny.agent.evidence import verify
        _, result = await verify(None, 'Today you spent 500 EUR.\n[F0]', 'question', ['spent: 12.00 EUR'], require_reference=True)
        self.assertEqual(result['reason'], 'unverified_value')
        self.assertEqual(result['diagnostic'], {'contains_digits': True, 'contains_currency_or_percent': False,
                         'contains_relative_date': True, 'reference_count': 1})
        self.assertNotIn('500', str(result))

    def test_only_inclusive_end_and_whole_labelled_values(self):
        values = lines({'start':'2026-11-23', 'end':'2026-11-30', 'spent_display':'12.00 EUR'})
        self.assertIn('2026-11-29', values[0])
        self.assertNotIn('2026-11-30', values[0])
        for bad in ['Your income is [F0]', '2026-11-30', '1200 cents', '500 EUR', '[F10]']:
            with self.assertRaises(ValueError):
                render(bad, values)
