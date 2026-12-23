"""LangGraph orchestration (P1-4..P1-7, Architecture §4.2).

Controlled multi-step medical workflow:
manifest -> identify resources -> deterministic plan validation ->
(targeted retrieval -> intermediate fact summarization)* -> final synthesis.

Distinct terminal nodes (never collapsed):
- no_data            -> empty facts only
- source_unavailable -> FHIR unreachable / hard error
- synthesis_failed   -> raw retrieved_facts + "Synthesis unavailable" banner
- clarify            -> ask the user to narrow the query
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langgraph.graph import END, StateGraph

from app.agent.deps import AgentDeps
from app.agent.nodes import discovery, planning, retrieval, synthesis, terminals
from app.agent.state import AgentState, initial_state


def _route_after_manifest(state: AgentState) -> str:
    return "source_unavailable" if state.get("manifest_error") else "screen_scope"


def build_agent_graph(deps: AgentDeps) -> Any:
    """Compile the controlled LangGraph agent with injected dependencies."""
    graph = StateGraph(AgentState)

    def bind(fn: Callable[[AgentState, AgentDeps], Any]) -> Callable[[AgentState], Any]:
        async def node(state: AgentState) -> dict[str, Any]:
            return await fn(state, deps)

        node.__name__ = fn.__name__
        return node

    graph.add_node("generate_manifest_tool_call", bind(discovery.generate_manifest_tool_call))
    graph.add_node("execute_manifest_tool", bind(discovery.execute_manifest_tool))
    graph.add_node("screen_scope", bind(discovery.screen_scope))
    graph.add_node("identify_relevant_resource_types", bind(planning.identify_relevant_resource_types))
    graph.add_node("validate_plan", bind(planning.validate_plan))
    graph.add_node("generate_resource_tool_call", bind(retrieval.generate_resource_tool_call))
    graph.add_node("execute_resource_tool", bind(retrieval.execute_resource_tool))
    graph.add_node("summarize_retrieved_facts", bind(retrieval.summarize_retrieved_facts))
    graph.add_node("advance_or_synthesize", bind(retrieval.advance_or_synthesize))
    graph.add_node("final_synthesis", bind(synthesis.final_synthesis))
    graph.add_node("no_data", bind(terminals.no_data))
    graph.add_node("source_unavailable", bind(terminals.source_unavailable))
    graph.add_node("synthesis_failed", bind(terminals.synthesis_failed))
    graph.add_node("clarify", bind(terminals.clarify))

    graph.set_entry_point("generate_manifest_tool_call")
    graph.add_edge("generate_manifest_tool_call", "execute_manifest_tool")
    graph.add_conditional_edges(
        "execute_manifest_tool",
        _route_after_manifest,
        {
            "screen_scope": "screen_scope",
            "source_unavailable": "source_unavailable",
        },
    )
    graph.add_conditional_edges(
        "screen_scope",
        discovery.route_after_screen,
        {
            "identify_relevant_resource_types": "identify_relevant_resource_types",
            "clarify": "clarify",
        },
    )
    graph.add_edge("identify_relevant_resource_types", "validate_plan")
    graph.add_conditional_edges(
        "validate_plan",
        planning.route_after_validate_plan,
        {
            "generate_resource_tool_call": "generate_resource_tool_call",
            "clarify": "clarify",
            "synthesis_failed": "synthesis_failed",
            "no_data": "no_data",
        },
    )
    graph.add_edge("generate_resource_tool_call", "execute_resource_tool")
    graph.add_edge("execute_resource_tool", "summarize_retrieved_facts")
    graph.add_edge("summarize_retrieved_facts", "advance_or_synthesize")
    graph.add_conditional_edges(
        "advance_or_synthesize",
        retrieval.route_after_advance,
        {
            "generate_resource_tool_call": "generate_resource_tool_call",
            "final_synthesis": "final_synthesis",
            "no_data": "no_data",
            "source_unavailable": "source_unavailable",
            "synthesis_failed": "synthesis_failed",
        },
    )
    graph.add_conditional_edges(
        "final_synthesis",
        synthesis.route_after_synthesis,
        {
            "synthesis_failed": "synthesis_failed",
            "no_data": "no_data",
            "done": END,
        },
    )
    for terminal in ("no_data", "source_unavailable", "synthesis_failed", "clarify"):
        graph.add_edge(terminal, END)

    return graph.compile()


async def run_agent(deps: AgentDeps, patient_id: str, question: str) -> AgentState:
    """Run one question end-to-end and return the final state."""
    graph = build_agent_graph(deps)
    state = initial_state(patient_id, question)
    return await graph.ainvoke(state)
