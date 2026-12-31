"""The order of the steps, as a LangGraph graph (decision 0020).

enter -> model (or the end, for a message that nobody may read)
         model -> reads, draft or hand_off -> model -> ... until the turn is over
                         draft -> confirm (waits for the customer) -> open_claim
"""
# LangGraph has types for these only in part.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false

from typing import Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from konsultant_ai.agent.state import State, Turn
from konsultant_ai.agent.steps import Steps
from konsultant_ai.agent.tools import open_calls

type Graph = CompiledStateGraph[State, Turn, State, State]
type Next = Literal["reads", "draft", "hand_off", "model", "__end__"]


def onward(state: State) -> Next:
    """Every call gets its result before the model is asked again: the API refuses a history with an
    open call."""
    names = {call.name for call in open_calls(state["messages"])}
    if state["reason"] and names:  # a consultant takes over: all that is left is the summary
        return "hand_off" if "hand_off" in names else "__end__"
    if names - {"open_claim", "hand_off"}:
        return "reads"
    if "open_claim" in names:
        return "draft"
    if "hand_off" in names:
        return "hand_off"
    if state["over"] or state["messages"][-1]["role"] == "assistant":
        return "__end__"
    return "model"


def after_draft(state: State) -> Next | Literal["confirm"]:
    return "confirm" if state["claim"] else onward(state)


def after_confirm(state: State) -> Literal["open_claim", "enter"]:
    """Without a yes it is a message like any other."""
    return "open_claim" if state["confirmed"] else "enter"


def build(steps: Steps, saver: BaseCheckpointSaver[str]) -> Graph:
    graph = StateGraph(State, Turn)
    graph.add_node("enter", steps.enter)
    graph.add_node("model", steps.model)
    graph.add_node("reads", steps.reads)
    graph.add_node("draft", steps.draft)
    graph.add_node("confirm", steps.confirm)
    graph.add_node("open_claim", steps.open_claim)
    graph.add_node("hand_off", steps.hand_off)
    graph.add_edge(START, "enter")
    for name in ("enter", "model", "reads", "open_claim", "hand_off"):
        graph.add_conditional_edges(name, onward)
    graph.add_conditional_edges("draft", after_draft)
    graph.add_conditional_edges("confirm", after_confirm)
    return graph.compile(checkpointer=saver)
