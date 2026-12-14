"""Shared sequence for both panel modes."""

from collections.abc import Callable
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send


def wire_panel_graph(
    graph: StateGraph[Any, Any, Any, Any],
    fan_out: Callable[[Any], list[Send]],
    after_debate: Callable[[Any], str],
) -> None:
    """Connect the shared panel nodes and debate routing on the supplied graph."""
    graph.add_edge(START, "research")
    graph.add_edge("research", "personas")
    graph.add_edge("personas", "prepare_reactions")
    graph.add_conditional_edges("prepare_reactions", fan_out, ["react_persona"])
    graph.add_edge("react_persona", "collect_reactions")
    graph.add_edge("collect_reactions", "debate")
    graph.add_conditional_edges("debate", after_debate, {"debate": "debate", "report": "report"})
    graph.add_edge("report", END)
