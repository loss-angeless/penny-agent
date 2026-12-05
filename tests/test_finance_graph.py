import asyncio
import json
from datetime import date

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from penny.agent.graph import Conversation, build_graph
from tests.test_finance_tools import make_tools, db


class FakeModel:
    def __init__(self, tool_name, arguments):
        self.tool_name = tool_name
        self.arguments = arguments

    def bind_tools(self, tools):
        self.registered = {t.name for t in tools}
        return self

    async def ainvoke(self, messages):
        if isinstance(messages[-1], ToolMessage):
            return AIMessage(content="Financial data ready.")

        assert self.tool_name in self.registered

        return AIMessage(
            content="",
            tool_calls=[{
                "name": self.tool_name,
                "args": self.arguments,
                "id": "finance_call",
            }],
        )


class FakeGuard:
    async def ainvoke(self, messages):
        return AIMessage(
            content='{"decision":"allow","reason":"test"}'
        )


@pytest.mark.parametrize("name,args", [
    (
        "get_expense_report",
        {
            "start_date": "2026-11-01",
            "end_date": "2026-11-30",
        },
    ),
    ("get_budget_status", {}),
    ("get_savings_progress", {}),
    ("get_financial_summary", {}),
])
def test_financial_graph(db, name, args):
    model = FakeModel(name, args)

    graph = build_graph(
        {},
        list(make_tools(db).values()),
        model=model,
        guard_model=FakeGuard(),
    )

    result = asyncio.run(
        Conversation(graph).ask(
            "Show my financial information",
            date(2026, 11, 30),
        )
    )

    trace = result["tool_trace"]

    assert trace[0]["name"] == name
    assert trace[1]["type"] == "tool_result"
    assert trace[1]["status"] == "success"

    data = json.loads(trace[1]["content"])

    assert isinstance(data, dict)

    if name == "get_expense_report":
        assert data["spent_cents"] == 131054


def test_explicit_allowlist(db):
    model = FakeModel("get_expense_report", {})

    build_graph(
        {},
        list(make_tools(db).values()),
        model=model,
        guard_model=FakeGuard(),
        allowed_tool_names=["get_expense_report"],
    )

    assert model.registered == {"get_expense_report"}

