"""Unified diff parsing.

GitHub accepts inline comments only on lines that appear in the diff, so everything that decides
where a finding may be anchored goes through ParsedPatch.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")


class LineKind(StrEnum):
    ADDED = "+"
    REMOVED = "-"
    CONTEXT = " "


@dataclass(frozen=True, slots=True)
class DiffLine:
    kind: LineKind
    text: str
    old_line: int | None
    new_line: int | None


@dataclass(slots=True)
class Hunk:
    new_start: int
    header: str
    lines: list[DiffLine] = field(default_factory=list)

    @property
    def new_lines(self) -> list[int]:
        return [line.new_line for line in self.lines if line.new_line is not None]


@dataclass(slots=True)
class ParsedPatch:
    hunks: list[Hunk]

    def new_side(self) -> dict[int, str]:
        """Commentable lines of the new revision: line number to text."""
        return {
            line.new_line: line.text
            for hunk in self.hunks
            for line in hunk.lines
            if line.new_line is not None
        }

    def in_one_hunk(self, start: int, end: int) -> bool:
        wanted = set(range(start, end + 1))
        return any(wanted <= set(hunk.new_lines) for hunk in self.hunks)


def parse_patch(patch: str) -> ParsedPatch:
    hunks: list[Hunk] = []
    old_line = new_line = 0
    # split("\n") and not splitlines(): source may contain form feeds or other separators that
    # splitlines() treats as line ends, which would shift every following line number.
    for raw in patch.split("\n"):
        if match := _HUNK.match(raw):
            old_line, new_line = int(match[1]), int(match[3])
            hunks.append(Hunk(new_start=new_line, header=match[5]))
            continue
        if not hunks or not raw or raw.startswith("\\"):
            continue  # preamble, trailing newline, or "\ No newline at end of file"
        text = raw[1:].removesuffix("\r")
        if raw[0] == "+":
            hunks[-1].lines.append(DiffLine(LineKind.ADDED, text, None, new_line))
            new_line += 1
        elif raw[0] == "-":
            hunks[-1].lines.append(DiffLine(LineKind.REMOVED, text, old_line, None))
            old_line += 1
        else:
            hunks[-1].lines.append(DiffLine(LineKind.CONTEXT, text, old_line, new_line))
            old_line += 1
            new_line += 1
    return ParsedPatch(hunks)
