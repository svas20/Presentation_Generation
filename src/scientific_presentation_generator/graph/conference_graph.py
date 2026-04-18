from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from scientific_presentation_generator.agents.poster_agent import poster_node
from scientific_presentation_generator.agents.presentation_agent import presentation_node
from scientific_presentation_generator.agents.research_understanding_agent import (
    research_understanding_node,
)
from scientific_presentation_generator.agents.video_agent import video_node
from scientific_presentation_generator.graph.state import ConferenceGraphState


def build_conference_graph():
    graph = StateGraph(ConferenceGraphState)

    graph.add_node("research_understanding", research_understanding_node)
    graph.add_node("presentation_agent", presentation_node)
    graph.add_node("poster_agent", poster_node)
    graph.add_node("video_agent", video_node)

    graph.add_edge(START, "research_understanding")

    graph.add_edge("research_understanding", "presentation_agent")
    graph.add_edge("research_understanding", "poster_agent")
    graph.add_edge("research_understanding", "video_agent")

    graph.add_edge("presentation_agent", END)
    graph.add_edge("poster_agent", END)
    graph.add_edge("video_agent", END)

    return graph.compile()
