"""Grounding: a finding survives only if the code it quotes is really in the diff.

This is the main defence against hallucinated findings and miscounted lines. The model has to
quote the code it is talking about, and the quote decides where the comment goes.
"""

from __future__ import annotations

import re

from pr_review.domain.diff import ParsedPatch, parse_patch
from pr_review.domain.models import ChangedFile, Finding, RejectedFinding

_GUTTER = re.compile(r"^[+\-. ]?\s*\d+ \| ?")


def validate_findings(
    findings: list[Finding], files: list[ChangedFile], min_confidence: float
) -> tuple[list[Finding], list[RejectedFinding]]:
    patches = {file.path: parse_patch(file.patch) for file in files if file.patch}
    valid: list[Finding] = []
    rejected: list[RejectedFinding] = []
    for finding in findings:
        result = _validate(finding, patches, min_confidence)
        if isinstance(result, Finding):
            valid.append(result)
        else:
            rejected.append(
                RejectedFinding(
                    agent=finding.agent,
                    path=finding.path,
                    line=finding.start_line,
                    title=finding.title,
                    reason=result,
                )
            )
    return valid, rejected


def _validate(
    finding: Finding, patches: dict[str, ParsedPatch], min_confidence: float
) -> Finding | str:
    patch = patches.get(finding.path)
    if patch is None:
        return "file is not part of the reviewed diff"
    if finding.confidence < min_confidence:
        return f"confidence {finding.confidence:.2f} is below {min_confidence:.2f}"
    if not finding.title or not (finding.recommendation or finding.suggested_code):
        return "not actionable: no title or recommendation"

    lines = patch.new_side()
    match = locate_quote(finding.evidence, lines, finding.start_line, finding.end_line)
    if match is None:
        return "quoted code does not appear in the diff"

    start, end = finding.start_line, finding.end_line
    replaces = finding.replaces_lines
    if not start <= match <= end:
        # The quote is real but the line number is off. Trust the quote, and stop offering a
        # one-click replacement, because its range can no longer be relied on.
        start, end = match, match + (end - start)
        replaces = False
    if not patch.in_one_hunk(start, end):
        # GitHub needs a multi-line comment to lie within one hunk.
        replaces = False
        start = start if start in lines else match
        while end > start and not patch.in_one_hunk(start, end):
            end -= 1

    suggestion = finding.suggested_code
    if suggestion is not None:
        original = [lines[n] for n in range(start, end + 1)]
        if _normalise(suggestion) == _normalise("\n".join(original)):
            suggestion, replaces = None, False
        elif replaces and not _safe_replacement(suggestion, original):
            replaces = False
    return finding.model_copy(
        update={
            "start_line": start,
            "end_line": end,
            "suggested_code": suggestion,
            "replaces_lines": replaces,
        }
    )


def locate_quote(quote: str, lines: dict[int, str], start: int, end: int) -> int | None:
    """Return the line where the quote begins, choosing the match nearest to start..end."""
    wanted = [_normalise(_GUTTER.sub("", part)) for part in quote.split("\n")]
    wanted = [part for part in wanted if part]
    if not wanted:
        return None
    code = [(n, text) for n, raw in sorted(lines.items()) if (text := _normalise(raw))]
    matches = [
        code[i][0]
        for i in range(len(code) - len(wanted) + 1)
        if all(_same(part, code[i + j][1]) for j, part in enumerate(wanted))
    ]

    def distance(n: int) -> int:
        return 0 if start <= n <= end else min(abs(n - start), abs(n - end))

    return min(matches, key=distance, default=None)


def _same(quoted: str, actual: str) -> bool:
    # Allow quoting part of a line, but not a fragment so short that it matches anything.
    return quoted == actual or (len(quoted) >= 8 and quoted in actual)


def _normalise(text: str) -> str:
    return " ".join(text.split())


def _safe_replacement(suggestion: str, original: list[str]) -> bool:
    if "[REDACTED:" in suggestion or any("[REDACTED:" in line for line in original):
        return False  # would commit our placeholder, or hide that the value needs rotating
    new = [line for line in suggestion.split("\n") if line.strip()]
    old = [line for line in original if line.strip()]
    # Models sometimes drop the indentation, which would break the file when applied.
    return not new or not old or _indent(new[0]) == _indent(old[0])


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]
