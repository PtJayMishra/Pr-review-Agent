"""Wires the nodes into a StateGraph.

    fetch_pr -> prepare_context -> [bug | security | style] -> collect_results
        collect_results -> schedule_retry -> (only the failed agents) -> collect_results
        collect_results -> validate -> aggregate -> report -> approval_gate -> publish

Any permanent error leads to handle_failure.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import RetryPolicy

from pr_review.config import Settings
from pr_review.domain import models
from pr_review.domain.errors import TransientError
from pr_review.domain.models import AgentName, ReviewStatus
from pr_review.graph.nodes import ReviewNodes
from pr_review.graph.state import ReviewState, agent_result
from pr_review.ports import GitHubGateway, LLMProvider

AGENT_NODES = {
    AgentName.BUG: "bug_agent",
    AgentName.SECURITY: "security_agent",
    AgentName.STYLE: "style_agent",
}
FAILURE = "handle_failure"
ReviewGraph = CompiledStateGraph[ReviewState, None, ReviewState, ReviewState]


def checkpoint_serializer() -> JsonPlusSerializer:
    """Allow exactly our own domain types to be rebuilt from a checkpoint."""
    names = [
        name
        for name, value in vars(models).items()
        if isinstance(value, type) and value.__module__ == models.__name__
    ]
    return JsonPlusSerializer(allowed_msgpack_modules=[(models.__name__, n) for n in names])


def _failed(state: ReviewState) -> bool:
    return state.get("status") in {ReviewStatus.FAILED, ReviewStatus.STALE}


def _next_or_fail(target: str) -> Callable[[ReviewState], str]:
    def route(state: ReviewState) -> str:
        return FAILURE if _failed(state) else target

    return route


def _start_agents(state: ReviewState) -> list[str]:
    if _failed(state):
        return [FAILURE]
    # With nothing to review there is still a report, which says so.
    return list(AGENT_NODES.values()) if state["batches"] else ["validate_results"]


def _agents_to_retry(state: ReviewState) -> list[str]:
    return [
        node
        for name, node in AGENT_NODES.items()
        if (result := agent_result(state, name)) and result.has_retryable_failures
    ]


def build_graph(
    settings: Settings,
    github: GitHubGateway,
    llm: LLMProvider,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> ReviewGraph:
    nodes = ReviewNodes(settings, github, llm)

    def after_collect(state: ReviewState) -> str:
        if _failed(state):
            return FAILURE
        if state["attempt"] < settings.review_max_agent_attempts and _agents_to_retry(state):
            return "schedule_retry"
        return "validate_results"

    def after_approval(state: ReviewState) -> str:
        return "publish_review" if state["decision"].approved else END

    graph = StateGraph(ReviewState)
    retry = RetryPolicy(max_attempts=2, initial_interval=2, retry_on=TransientError)
    graph.add_node("fetch_pr", nodes.fetch_pr, retry_policy=retry)
    graph.add_node("prepare_context", nodes.prepare_context, retry_policy=retry)
    graph.add_node("bug_agent", nodes.bug_agent)
    graph.add_node("security_agent", nodes.security_agent)
    graph.add_node("style_agent", nodes.style_agent)
    graph.add_node("collect_results", nodes.collect_results)
    graph.add_node("schedule_retry", nodes.schedule_retry)
    graph.add_node("validate_results", nodes.validate_results)
    graph.add_node("aggregate_findings", nodes.aggregate_findings)
    graph.add_node("generate_report", nodes.generate_report)
    graph.add_node("approval_gate", nodes.approval_gate)
    graph.add_node("publish_review", nodes.publish_review)
    graph.add_node(FAILURE, nodes.handle_failure)

    def targets(*names: str) -> dict[Hashable, str]:
        return {name: name for name in names}

    agents = AGENT_NODES.values()
    graph.add_edge(START, "fetch_pr")
    graph.add_conditional_edges(
        "fetch_pr", _next_or_fail("prepare_context"), targets("prepare_context", FAILURE)
    )
    graph.add_conditional_edges(
        "prepare_context", _start_agents, targets(*agents, "validate_results", FAILURE)
    )
    # Separate edges and not one joined edge: a retry runs only some agents, and a joined edge
    # would wait for all three. Parallel agents share a superstep, so this still runs once.
    for agent in agents:
        graph.add_edge(agent, "collect_results")
    graph.add_conditional_edges(
        "collect_results", after_collect, targets("schedule_retry", "validate_results", FAILURE)
    )
    graph.add_conditional_edges("schedule_retry", _agents_to_retry, targets(*agents))
    graph.add_edge("validate_results", "aggregate_findings")
    graph.add_edge("aggregate_findings", "generate_report")
    graph.add_edge("generate_report", "approval_gate")
    graph.add_conditional_edges("approval_gate", after_approval, targets("publish_review", END))
    graph.add_conditional_edges("publish_review", _next_or_fail(END), targets(END, FAILURE))
    graph.add_edge(FAILURE, END)
    return graph.compile(checkpointer=checkpointer, name="pr_review")
