"""Exercise the shared graph using a deterministic model and a real MCP server."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from langchain_core.messages import AIMessage, ToolMessage
import yaml

from penny.agent.graph import Conversation, build_graph
from simulation.runtime.runner import run

ROOT = Path(__file__).resolve().parents[1]


class FakeModel:
    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages):
        if isinstance(messages[-1], ToolMessage):
            if messages[-1].name == 'get_balance':
                return AIMessage(content="The bank data is ready.\n[F0]")
            return AIMessage(content="The bank data is ready.")
        text = messages[-1].content
        if "movements" in text:
            return AIMessage(content="", tool_calls=[{"name": "get_transactions", "args": {
                "start_date": "2026-12-01", "end_date": "2026-12-31"}, "id": "transactions"}])
        return AIMessage(content="", tool_calls=[{"name": "get_balance", "args": {}, "id": "balance"}])


class FakeGuard:
    async def ainvoke(self, messages):
        return AIMessage(content='{"decision":"allow","reason":"test"}')


class GraphIntegrationTests(unittest.TestCase):
    def test_model_failure_and_repeated_tool_calls_are_bounded(self):
        class FailingModel(FakeModel):
            async def ainvoke(self, messages):
                raise RuntimeError("model unavailable")

        class LoopModel(FakeModel):
            async def ainvoke(self, messages):
                return AIMessage(content="", tool_calls=[{"name": "missing", "args": {}, "id": "loop"}])

        async def run_case(model):
            conversation = Conversation(build_graph({}, [], model, FakeGuard()))
            from datetime import date
            with self.assertRaises(Exception):
                await conversation.ask("What is my balance?", date(2026, 12, 1))
            self.assertEqual(conversation.history, [])

        asyncio.run(run_case(FailingModel()))
        asyncio.run(run_case(LoopModel()))

    def test_graph_uses_mcp_and_preserves_simulated_time(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            scenario = {
                "profile": "A",
                "profile_file": str(ROOT / "simulation/datasets/profiles/profile_A_config.json"),
                "history_file": str(ROOT / "simulation/datasets/profiles/profile_A.csv"),
                "events": [{"day": 1, "type": "message", "text": "What is my balance?"},
                           {"day": 1, "type": "message", "text": "Show my movements"}],
            }
            scenario_path = folder / "scenario.yml"
            scenario_path.write_text(yaml.safe_dump(scenario), encoding="utf-8")
            config = yaml.safe_load((ROOT / "config/simulation_profile_A.yml").read_text(encoding="utf-8"))
            config["paths"]["output"] = str(folder / "output")
            config["simulation"].update({"scenario": str(scenario_path), "duration_days": 1})
            config_path = folder / "config.yml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            output = run(config_path, agent_factory=lambda config, tools: Conversation(build_graph(config, tools, FakeModel(), FakeGuard())))
            events = json.loads((output / "events.json").read_text(encoding="utf-8"))
            messages = [event for event in events if event["type"] == "message"]
            self.assertEqual(len(messages), 2)
            self.assertFalse(any("error" in event for event in messages), messages)
            first = messages[0]["response"]["tool_trace"]
            self.assertEqual(first[0]["name"], "get_balance")
            self.assertEqual(json.loads(first[1]["content"])["balance_display"], "12934.97 EUR")
            second = messages[1]["response"]["tool_trace"]
            self.assertEqual(second[0]["name"], "get_transactions")
            self.assertEqual(json.loads(second[1]["content"])["transactions"], [])


if __name__ == "__main__":
    unittest.main()
