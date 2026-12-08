import asyncio
from datetime import date

from langchain_core.messages import AIMessage, ToolMessage

from penny.agent.graph import Conversation, build_graph
from penny.agent.tools.memory_tools import memory_tools
from penny.proactive.memory import Autonomy
from penny.storage.db import PennyDB


def test_memory_tools_use_the_database_connection_on_its_own_thread(tmp_path):
    db = PennyDB(tmp_path / 'state.db')
    tools = {item.name: item for item in memory_tools(db, 'A')}

    async def exercise():
        reminder = await tools['create_financial_reminder'].ainvoke(
            {'description': 'Pay the utility bill', 'due_at': '2026-12-10'}
        )
        pending = await tools['list_financial_reminders'].ainvoke({})
        assert pending[0]['reminder_id'] == reminder['id']
        changed = await tools['update_financial_reminder'].ainvoke(
            {'reminder_id': reminder['id'], 'description': 'Pay the gas bill', 'due_at': '2026-12-11'}
        )
        assert changed['updated']
        assert (await tools['cancel_financial_reminder'].ainvoke({'reminder_id': reminder['id']}))['cancelled']
        assert await tools['list_financial_reminders'].ainvoke({}) == []
        await tools['set_response_preference'].ainvoke({'preference': 'Friendly and informal'})

    try:
        asyncio.run(exercise())
        assert Autonomy(db, 'A').state()['response_preference'] == 'Friendly and informal'
        assert 'Friendly and informal' in (tmp_path / 'preferences.md').read_text(encoding='utf-8')
    finally:
        db.close()


def test_memory_tool_runs_through_the_agent_graph(tmp_path):
    class Model:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            if isinstance(messages[-1], ToolMessage):
                return AIMessage(content='Reminder saved.')
            return AIMessage(content='', tool_calls=[{
                'name': 'create_financial_reminder',
                'args': {'description': 'Pay the utility bill', 'due_at': '2026-12-10'},
                'id': 'reminder-test',
            }])

    class Guard:
        async def ainvoke(self, messages):
            return AIMessage(content='{"decision":"allow","reason":"test"}')

    db = PennyDB(tmp_path / 'state.db')
    try:
        conversation = Conversation(build_graph({}, memory_tools(db, 'A'), Model(), Guard()))
        denied = asyncio.run(conversation.ask('What is my balance?', date(2026, 12, 8)))
        assert denied['tool_trace'][1]['status'] == 'error'
        assert not Autonomy(db, 'A').reminders()
        result = asyncio.run(conversation.ask('Remind me on December 10 to pay the utility bill', date(2026, 12, 8)))
        assert 'Reminder saved for 2026-12-10' in result['text']
        assert result['tool_trace'][1]['status'] == 'success'
        assert Autonomy(db, 'A').reminders()[0]['description'] == 'Pay the utility bill'
    finally:
        db.close()
