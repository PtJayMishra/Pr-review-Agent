"""Markdown for GitHub comments and for the full report.

Model output is influenced by untrusted PR content, so prose is neutralised: no mentions, no
HTML, no images, and no way to forge our idempotency markers.
"""

from __future__ import annotations

import re

from pr_review.domain.models import AgentName, Finding, ReviewReport, Severity
from pr_review.github.markers import finding_marker, review_marker

# GitHub rejects bodies above 65,536 characters.
MAX_BODY = 60_000
_ICON = {
    Severity.CRITICAL: "🔴",
    Severity.HIGH: "🟠",
    Severity.MEDIUM: "🟡",
    Severity.LOW: "🔵",
}
_TITLE = {
    AgentName.BUG: "Bug detection",
    AgentName.SECURITY: "Security analysis",
    AgentName.STYLE: "Code style",
}
_CODE_SPAN = re.compile(r"(`[^`\n]+`)")


def safe_text(text: str) -> str:
    parts = _CODE_SPAN.split(text)
    for i in range(0, len(parts), 2):  # odd items are code spans, which GitHub leaves alone
        parts[i] = (
            parts[i]
            .replace("<", "&lt;")
            .replace("![", "!\u200b[")
            .replace("`", "\\`")
            .replace("@", "@\u200b")
        )
    return _defuse_markers("".join(parts))


def _defuse_markers(text: str) -> str:
    return text.replace("<!--", "<!\u200b--")


def _fence(code: str, info: str = "") -> str:
    code = _defuse_markers(code)
    longest = max((len(run) for run in re.findall(r"`+", code)), default=0)
    ticks = "`" * max(3, longest + 1)
    body = f"{code}\n" if code else ""
    return f"{ticks}{info}\n{body}{ticks}"


def _label(finding: Finding) -> str:
    text = finding.category.replace("_", " ")
    if finding.cwe and re.fullmatch(r"CWE-\d+", finding.cwe):
        text += f", {finding.cwe}"
    return text


def _location(finding: Finding) -> str:
    lines = str(finding.start_line)
    if finding.end_line > finding.start_line:
        lines += f"-{finding.end_line}"
    return f"`{finding.path.replace('`', '')}:{lines}`"


def finding_body(finding: Finding, *, inline: bool) -> str:
    """One finding. inline=True allows a GitHub suggestion block with an Apply button."""
    parts = [
        f"{_ICON[finding.severity]} **{finding.severity.value.capitalize()}: "
        f"{safe_text(finding.title)}** ({_label(finding)})",
        safe_text(finding.description),
    ]
    if finding.explanation:
        parts.append(f"**Why:** {safe_text(finding.explanation)}")
    if finding.impact:
        parts.append(f"**Impact:** {safe_text(finding.impact)}")
    if finding.recommendation:
        parts.append(f"**Fix:** {safe_text(finding.recommendation)}")
    if finding.suggested_code is not None:
        exact = inline and finding.replaces_lines
        parts.append(_fence(finding.suggested_code, "suggestion" if exact else ""))
    if finding.also_reported_by:
        names = ", ".join(agent.value for agent in finding.also_reported_by)
        parts.append(f"_Also reported by: {names}_")
    return "\n\n".join(parts)


def inline_comment(finding: Finding) -> dict[str, object]:
    comment: dict[str, object] = {
        "path": finding.path,
        "line": finding.end_line,
        "side": "RIGHT",
        "body": f"{finding_body(finding, inline=True)[:MAX_BODY]}\n\n{finding_marker(finding.id)}",
    }
    if finding.end_line > finding.start_line:
        comment |= {"start_line": finding.start_line, "start_side": "RIGHT"}
    return comment


def _overview(report: ReviewReport, findings: list[Finding]) -> list[str]:
    counts = {s: sum(f.severity is s for f in findings) for s in Severity}
    coverage = report.coverage
    parts = [
        f"**{report.quality.verdict}** (score {report.quality.score}/100). "
        f"{report.quality.summary}",
        "| Critical | High | Medium | Low | Total |\n|---|---|---|---|---|\n"
        f"| {' | '.join(str(counts[s]) for s in Severity)} | {len(findings)} |",
        f"Reviewed {coverage.files_reviewed} of {coverage.files_changed} changed files at "
        f"`{report.head_sha[:7]}`.",
    ]
    if coverage.failures:
        parts.append(
            "⚠️ **Incomplete review:**\n" + "\n".join(f"- {safe_text(f)}" for f in coverage.failures)
        )
    if coverage.skipped:
        rows = [
            f"- `{s.path.replace('`', '')}`: {safe_text(s.reason)}" for s in coverage.skipped[:50]
        ]
        if len(coverage.skipped) > 50:
            rows.append(f"- and {len(coverage.skipped) - 50} more")
        parts.append(
            f"<details><summary>Files not reviewed ({len(coverage.skipped)})</summary>\n\n"
            + "\n".join(rows)
            + "\n\n</details>"
        )
    return parts


def summary_body(
    report: ReviewReport, selected: list[Finding], not_inline: list[Finding], already_posted: int
) -> str:
    """The review's main comment. Findings without an inline comment are written out here."""
    parts = ["## AI code review", *_overview(report, selected)]
    if already_posted:
        parts.append(f"{already_posted} finding(s) were already posted by an earlier review.")
    footer = (
        "_Generated by an AI reviewer and released by a maintainer's approval or configuration. "
        "It does not approve or block this PR._\n\n" + review_marker(report.review_id)
    )
    size = sum(len(part) + 2 for part in parts) + len(footer) + 200
    if not_inline:
        parts.append("### Findings without an inline comment")
    for index, finding in enumerate(not_inline):
        text = (
            f"{_location(finding)}\n\n{finding_body(finding, inline=False)}\n\n"
            f"{finding_marker(finding.id)}"
        )
        if size + len(text) + 2 > MAX_BODY:
            parts.append(f"{len(not_inline) - index} more finding(s) did not fit in this comment.")
            break
        parts.append(text)
        size += len(text) + 2
    return "\n\n".join([*parts, footer])


def full_report(report: ReviewReport) -> str:
    """The complete report, grouped by agent, for the reviewer who decides what to publish."""
    parts = [
        f"# Review of {report.pr}: {safe_text(report.pr_title)}",
        *_overview(report, report.findings),
    ]
    for agent in AgentName:
        own = [f for f in report.findings if f.agent is agent]
        parts.append(f"## {_TITLE[agent]} ({len(own)})")
        if not own:
            parts.append("No findings.")
        for finding in own:
            parts.append(
                f"### {_location(finding)}\n\n"
                f"id `{finding.id}`, confidence {finding.confidence:.0%}\n\n"
                f"{finding_body(finding, inline=False)}"
            )
    parts.append("## Run details")
    rows = [
        f"| {a.agent.value} | {a.batches_completed} | {a.batches_failed} | {a.llm_calls} "
        f"| {a.llm_latency_seconds:.1f}s | {a.usage.input_tokens} | {a.usage.output_tokens} "
        f"| {', '.join(a.models) or '-'} |"
        for a in report.agents
    ]
    parts.append(
        "| Agent | Batches | Failed | LLM calls | LLM time | Input tokens | Output tokens | Model |"
        "\n|---|---|---|---|---|---|---|---|\n" + "\n".join(rows)
    )
    parts.append(
        f"{report.duplicates_removed} duplicate(s) merged; "
        f"{len(report.rejected)} finding(s) rejected by validation."
    )
    if report.rejected:
        parts.append(
            "\n".join(
                f"- {r.agent.value}, `{r.path.replace('`', '')}:{r.line}`: "
                f"{safe_text(r.title)} ({r.reason})"
                for r in report.rejected
            )
        )
    return "\n\n".join(parts) + "\n"
