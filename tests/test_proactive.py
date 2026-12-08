"""Tests for the proactive model decision and guardrails."""
from datetime import date
import unittest
from langchain_core.messages import AIMessage
from penny.proactive.decision import ProactiveDecision

CONFIG = {"model": {"name": "fake", "base_url": "http://localhost"}}

class ProactiveDecisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_selection_validates_id_and_stale_warning(self):
        class FakeModel:
            def __init__(self): self.responses = [
                '{"send":true,"event_id":"finance:a","message":"A check-in is available."}',
                '{"supported":true,"reason":"supported"}',
                '{"decision":"allow","reason":"safe"}']
            async def ainvoke(self, _messages): return AIMessage(content=self.responses.pop(0))
        decision = ProactiveDecision(CONFIG['model'], FakeModel())
        result = await decision.choose([{'event_id':'finance:a','source':'finance','facts':{}}], date(2026,12,1), True, '2026-11-30')
        self.assertEqual(result['status'], 'ready')
        self.assertIn('out of date', result['message'])
        self.assertIn('2026-11-30', result['message'])

        class WrongModel:
            async def ainvoke(self, _messages): return AIMessage(content='{"send":true,"event_id":"unknown","message":"hello"}')
        result = await ProactiveDecision(CONFIG['model'], WrongModel()).choose([{'event_id':'finance:a','facts':{}}], date(2026,12,1))
        self.assertEqual(result['status'], 'error')

        class UngroundedModel:
            def __init__(self): self.responses = [
                '{"send":true,"event_id":"finance:a","message":"Spend 500 EUR today."}',
                '{"supported":false,"reason":"amount was not supplied"}']
            async def ainvoke(self, _messages): return AIMessage(content=self.responses.pop(0))
        result = await ProactiveDecision(CONFIG['model'], UngroundedModel()).choose([{'event_id':'finance:a','facts':{}}], date(2026,12,1))
        self.assertEqual((result['status'], result['reason']), ('blocked', 'unsupported_facts'))
