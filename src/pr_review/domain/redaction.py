"""Masks well-known credential formats before code leaves the GitHub adapter.

Everything downstream (LLM provider, LangSmith, checkpoints, PR comments) sees the placeholder.
The placeholder names the credential type, so the security agent can still report the leak.
Line counts are preserved because findings are anchored by line number.
"""

from __future__ import annotations

import re

_TOKENS: list[tuple[str, re.Pattern[str]]] = [
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_\w{60,})\b")),
    ("anthropic-key", re.compile(r"\bsk-ant-[\w-]{20,}")),
    ("openai-key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}")),
    ("slack-token", re.compile(r"\bxox[abeoprs]-[A-Za-z0-9-]{10,}")),
    ("stripe-key", re.compile(r"\b[rs]k_live_[A-Za-z0-9]{16,}")),
    ("google-api-key", re.compile(r"\bAIza[\w-]{35}")),
    ("jwt", re.compile(r"\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,}")),
]
_URL_PASSWORD = re.compile(r"(\b[a-z][a-z0-9+.-]*://[^\s:/@'\"]+:)([^\s@/'\"{}$<>]{3,})(@)", re.I)
_KEY_BEGIN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
_KEY_END = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
_KEY_BODY = re.compile(r"^[+\- ]?[\s'\"]*[A-Za-z0-9+/=]{16,}(?:\\n)?[\s'\",+\\]*$")


def redact(text: str) -> str:
    out: list[str] = []
    in_key = False
    for line in text.split("\n"):
        if in_key:
            if _KEY_END.search(line):
                in_key = False
            elif _KEY_BODY.match(line):
                # Keep a diff marker if there is one, so the patch still parses.
                marker = line[0] if line[0] in "+- " else ""
                out.append(f"{marker}[REDACTED:private-key]")
                continue
            elif line.strip("+- \r"):
                in_key = False  # not key material: the block was cut short
        begin = _KEY_BEGIN.search(line)
        if begin:
            end = _KEY_END.search(line, begin.end())
            if end:
                line = f"{line[: begin.end()]}[REDACTED:private-key]{line[end.start() :]}"
            else:
                in_key = True
                rest = line[begin.end() :]
                if len(rest.strip()) > 16:
                    line = f"{line[: begin.end()]}[REDACTED:private-key]"
        for name, pattern in _TOKENS:
            line = pattern.sub(f"[REDACTED:{name}]", line)
        line = _URL_PASSWORD.sub(r"\1[REDACTED:password]\3", line)
        out.append(line)
    return "\n".join(out)
