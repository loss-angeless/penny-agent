"""Build the graph with tools provided by the MCP client."""
from typing import Annotated, TypedDict
from langchain_core.messages import AnyMessage, SystemMessage
from langchain_ollama import ChatOllama
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition

class State(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]

def build_graph(model_config, tools):
    """Build a graph without calling the model. The caller manages MCP tools."""
    model = ChatOllama(model=model_config["name"], base_url=model_config["base_url"], temperature=model_config.get("temperature", 0)).bind_tools(tools)
    def call_model(state):
        prompt = SystemMessage(content="You are Penny, a personal finance assistant. Use tools for data and calculations; do not make up numbers. Say when data is missing.")
        return {"messages": [model.invoke([prompt, *state["messages"]])]}
    graph = StateGraph(State)
    graph.add_node("model", call_model)
    graph.add_node("tools", ToolNode(tools))
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", tools_condition)
    graph.add_edge("tools", "model")
    return graph.compile()
