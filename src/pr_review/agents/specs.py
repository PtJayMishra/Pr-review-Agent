"""The three agents: prompt, output schema, and mapping to the shared Finding model."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from pr_review.agents.prompts import BUG_PROMPT, SECURITY_PROMPT, STYLE_PROMPT
from pr_review.agents.schemas import (
    BugItem,
    BugReport,
    SecurityItem,
    SecurityReport,
    StyleItem,
    StyleReport,
)
from pr_review.domain.models import AgentName, Finding, Severity


@dataclass(frozen=True, slots=True)
class AgentSpec:
    name: AgentName
    system_prompt: str
    schema: type[BaseModel]
    to_finding: Callable[[Any], Finding]


def _shared(item: BugItem | SecurityItem | StyleItem) -> dict[str, Any]:
    return {
        "category": item.category,
        "title": item.title.strip(),
        "description": item.description.strip(),
        "path": item.path.strip(),
        "start_line": item.start_line,
        "end_line": max(item.start_line, item.end_line),
        "confidence": min(max(item.confidence, 0.0), 1.0),
        "evidence": item.code_quote,
        "suggested_code": item.suggested_code,
        "replaces_lines": item.suggestion_replaces_lines and item.suggested_code is not None,
    }


def _bug(item: BugItem) -> Finding:
    return Finding(
        agent=AgentName.BUG,
        severity=Severity(item.severity),
        explanation=item.explanation.strip(),
        recommendation=item.fix.strip(),
        **_shared(item),
    )


def _security(item: SecurityItem) -> Finding:
    return Finding(
        agent=AgentName.SECURITY,
        severity=Severity(item.severity),
        explanation=item.attack_path.strip(),
        impact=item.impact.strip(),
        cwe=item.cwe,
        recommendation=item.remediation.strip(),
        **_shared(item),
    )


def _style(item: StyleItem) -> Finding:
    severity = Severity(item.severity)
    return Finding(
        agent=AgentName.STYLE,
        # Style must never outrank a real defect, whatever the model says.
        severity=severity if severity.rank >= Severity.MEDIUM.rank else Severity.MEDIUM,
        explanation=item.explanation.strip(),
        recommendation=item.improvement.strip(),
        **_shared(item),
    )


AGENT_SPECS: dict[AgentName, AgentSpec] = {
    AgentName.BUG: AgentSpec(AgentName.BUG, BUG_PROMPT, BugReport, _bug),
    AgentName.SECURITY: AgentSpec(AgentName.SECURITY, SECURITY_PROMPT, SecurityReport, _security),
    AgentName.STYLE: AgentSpec(AgentName.STYLE, STYLE_PROMPT, StyleReport, _style),
}
