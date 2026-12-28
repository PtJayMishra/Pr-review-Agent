"""What each agent must return.

These are wire schemas. Every field is required and there are no numeric constraints, because
strict structured output supports neither defaults nor ranges on all providers. Ranges are
enforced when converting to the domain model.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SeverityName = Literal["critical", "high", "medium", "low"]


class _Location(BaseModel):
    path: str = Field(description="File path exactly as given in the file header")
    start_line: int = Field(description="First affected line, using the numbers shown")
    end_line: int = Field(description="Last affected line; equal to start_line for one line")
    code_quote: str = Field(
        description="The affected line or lines copied verbatim, without marker or line number"
    )


class _Suggestion(BaseModel):
    suggested_code: str | None = Field(
        description="Corrected code with its original indentation, or null if no concrete code "
        "change applies"
    )
    suggestion_replaces_lines: bool = Field(
        description="True only if suggested_code can replace start_line to end_line exactly as "
        "it is, leaving a valid file"
    )
    confidence: float = Field(description="Probability from 0 to 1 that this is a real issue")


class BugItem(_Location, _Suggestion):
    category: Literal[
        "logic_error",
        "runtime_exception",
        "null_reference",
        "incorrect_condition",
        "edge_case",
        "performance",
        "error_handling",
        "concurrency",
        "resource_leak",
        "intent_mismatch",
    ]
    severity: SeverityName
    title: str = Field(description="Short, specific summary, under 80 characters")
    description: str = Field(description="What is wrong")
    explanation: str = Field(description="The inputs or state that trigger it, and the result")
    fix: str = Field(description="How to correct it, in one or two sentences")


class SecurityItem(_Location, _Suggestion):
    category: Literal[
        "sql_injection",
        "command_injection",
        "other_injection",
        "xss",
        "hardcoded_secret",
        "authentication",
        "authorization",
        "insecure_api",
        "input_validation",
        "path_traversal",
        "ssrf",
        "insecure_deserialization",
        "cryptography",
        "sensitive_data_exposure",
        "misconfiguration",
        "vulnerable_dependency",
    ]
    severity: SeverityName
    cwe: str | None = Field(description="CWE identifier such as CWE-89, or null if unsure")
    title: str = Field(description="Short, specific summary, under 80 characters")
    description: str = Field(description="The vulnerability")
    attack_path: str = Field(description="How untrusted input or an attacker reaches this code")
    impact: str = Field(description="What an attacker gains")
    remediation: str = Field(description="How to fix it, in one or two sentences")


class StyleItem(_Location, _Suggestion):
    category: Literal[
        "naming",
        "duplication",
        "unnecessary_code",
        "formatting",
        "readability",
        "complexity",
        "maintainability",
        "project_guideline",
    ]
    severity: SeverityName
    title: str = Field(description="Short, specific summary, under 80 characters")
    description: str = Field(description="The violation")
    explanation: str = Field(description="Why it matters, citing the project guideline if any")
    improvement: str = Field(description="The recommended change, in one or two sentences")


class BugReport(BaseModel):
    findings: list[BugItem]


class SecurityReport(BaseModel):
    findings: list[SecurityItem]


class StyleReport(BaseModel):
    findings: list[StyleItem]
