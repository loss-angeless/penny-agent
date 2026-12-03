"""One tool-using LangGraph agent, shared by Penny's interfaces."""
from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_ollama import ChatOllama
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition


class State(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


def build_graph(model_config, tools, model=None):
    """Build the agent. Tools are supplied by the caller and can be extended."""
    if model is None:
        model = ChatOllama(
            model=model_config["name"],
            base_url=model_config["base_url"],
            temperature=model_config.get("temperature", 0),
            reasoning=False,
        )
    bound = model.bind_tools(tools)

    async def call_model(state):
        prompt = SystemMessage(content=(
            "You are Penny, a personal finance assistant. Respond in the user's language. "
            "Use tools for financial data; never invent amounts or compute financial reports yourself. "
            "When reporting money, copy the tool's balance_display or amount_display exactly; never convert cents yourself. "
            "For a single day's transactions, call get_transactions with only start_date. "
            "For a range, both start_date and end_date include the specified days. "
            "If a tool reports a data_warning, tell the user exactly what the warning says. "
            "If a requested capability is not available, say so. Use the date in the user's context."
        ))
        return {"messages": [await bound.ainvoke([prompt, *state["messages"]])]}

    graph = StateGraph(State)
    graph.add_node("model", call_model)
    graph.add_node("tools", ToolNode(tools))
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", tools_condition)
    graph.add_edge("tools", "model")
    return graph.compile()


class Conversation:
    """Keep the user-facing history and return a trace for each turn."""

    def __init__(self, graph):
        self.graph = graph
        self.history = []

    async def ask(self, text, current_date):
        message = HumanMessage(content=f"Current date: {current_date.isoformat()}\nUser message: {text}")
        previous = self.history[-20:]
        state = await self.graph.ainvoke({"messages": [*previous, message]}, {"recursion_limit": 16})
        new_messages = state["messages"][len(previous) + 1:]
        trace = []
        for item in new_messages:
            if getattr(item, "tool_calls", None):
                trace.extend({"type": "tool_call", "name": call["name"], "arguments": call["args"], "id": call["id"]}
                             for call in item.tool_calls)
            if isinstance(item, ToolMessage):
                trace.append({"type": "tool_result", "name": item.name, "id": item.tool_call_id,
                              "content": item.content, "status": item.status})
        final = new_messages[-1] if new_messages else None
        if final is None or getattr(final, "tool_calls", None) or not isinstance(final.content, str) or not final.content.strip():
            raise ValueError("The model did not produce a final answer")
        self.history.extend([message, final])
        return {"type": "agent_response", "text": final.content, "tool_trace": trace}
