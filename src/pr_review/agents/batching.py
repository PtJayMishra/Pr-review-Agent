"""Selects reviewable files, renders them with context, and packs them into batches."""

from __future__ import annotations

from fnmatch import fnmatch
from pathlib import PurePosixPath

from pr_review.domain.diff import Hunk, LineKind, parse_patch
from pr_review.domain.models import ChangedFile, CodeBatch, SkippedFile

_GENERATED_NAMES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "pipfile.lock",
    "cargo.lock", "gemfile.lock", "composer.lock", "go.sum", "npm-shrinkwrap.json", "bun.lock",
}  # fmt: skip
_GENERATED_GLOBS = ["*.min.js", "*.min.css", "*.map", "*.snap", "*_pb2.py", "*.pb.go", "*.svg"]
_VENDORED_DIRS = {"node_modules", "vendor", "third_party", "dist", "__snapshots__"}


def select_files(
    files: list[ChangedFile], ignore_globs: list[str]
) -> tuple[list[ChangedFile], list[SkippedFile]]:
    selected: list[ChangedFile] = []
    skipped: list[SkippedFile] = []
    for file in files:
        if reason := _skip_reason(file, ignore_globs):
            skipped.append(SkippedFile(path=file.path, reason=reason))
        else:
            selected.append(file)
    return selected, skipped


def _skip_reason(file: ChangedFile, ignore_globs: list[str]) -> str | None:
    path = PurePosixPath(file.path)
    name = path.name.lower()
    if any(fnmatch(file.path, glob) for glob in ignore_globs):
        return "excluded by configuration"
    if name in _GENERATED_NAMES or any(fnmatch(name, glob) for glob in _GENERATED_GLOBS):
        return "generated file"
    if _VENDORED_DIRS & set(path.parts[:-1]):
        return "vendored or build output"
    if file.status == "removed":
        return "file deleted"
    if not file.patch:
        if file.additions + file.deletions == 0:
            return "no text changes (binary, mode change or pure rename)"
        return "GitHub did not provide a diff (too large)"
    return None


def build_batches(
    files: list[ChangedFile], *, max_chars: int, max_batches: int, context_lines: int
) -> tuple[list[CodeBatch], list[SkippedFile]]:
    """Pack rendered files into batches in path order, which keeps related files together.

    Files that do not fit within max_batches are returned as skipped, never dropped silently.
    """
    batches: list[CodeBatch] = []
    skipped: dict[str, SkippedFile] = {}
    size = 0
    for file in sorted(files, key=lambda f: f.path):
        for segment in render_file(file, context_lines=context_lines, max_chars=max_chars):
            if not batches or size + len(segment) > max_chars:
                if len(batches) >= max_batches:
                    skipped[file.path] = SkippedFile(
                        path=file.path,
                        reason="over the REVIEW_MAX_BATCHES limit (fully or partly unreviewed)",
                    )
                    break
                batches.append(CodeBatch(id=f"b{len(batches) + 1}", paths=[], segments=[]))
                size = 0
            batch = batches[-1]
            batch.segments.append(segment)
            size += len(segment)
            if file.path not in batch.paths:
                batch.paths.append(file.path)
    return batches, list(skipped.values())


def render_file(file: ChangedFile, *, context_lines: int, max_chars: int) -> list[str]:
    """Render a file as one or more self-contained segments of at most about max_chars."""
    hunks = parse_patch(file.patch or "").hunks
    source = file.content.split("\n") if file.content is not None else []
    renamed = f", renamed from {file.previous_path}" if file.previous_path else ""
    header = f"### File: {file.path} ({file.status}{renamed})"

    segments: list[str] = []
    current = [header]
    size = len(header)
    for index, hunk in enumerate(hunks):
        first, last = _span(hunk)
        floor = _span(hunks[index - 1])[1] + 1 if index else 1
        ceiling = _span(hunks[index + 1])[0] - 1 if index + 1 < len(hunks) else len(source)
        # Neighbouring hunks share the gap between them; only the later one shows it.
        before = range(max(floor, first - context_lines), first)
        after_end = min(ceiling, last + context_lines)
        if index + 1 < len(hunks):
            after_end = min(after_end, _span(hunks[index + 1])[0] - context_lines - 1)
        after = range(last + 1, after_end + 1)

        lines = [f"@@ {hunk.header}".rstrip()]
        lines += [_line(".", n, source[n - 1]) for n in before if n <= len(source)]
        lines += [_line(entry.kind.value, entry.new_line, entry.text) for entry in hunk.lines]
        lines += [_line(".", n, source[n - 1]) for n in after if n <= len(source)]

        hunk_size = sum(len(line) + 1 for line in lines)
        if size + hunk_size > max_chars and len(current) > 1:
            segments.append("\n".join(current))
            current, size = [header], len(header)
        for line in lines:
            if size + len(line) + 1 > max_chars and len(current) > 1:
                segments.append("\n".join(current))
                current, size = [f"{header} (continued)"], len(header) + 12
            current.append(line)
            size += len(line) + 1
    if len(current) > 1:
        segments.append("\n".join(current))
    return segments


def _span(hunk: Hunk) -> tuple[int, int]:
    numbers = hunk.new_lines
    # A pure deletion has no new-side lines; "+5,0" means "after line 5".
    return (numbers[0], numbers[-1]) if numbers else (hunk.new_start + 1, hunk.new_start)


def _line(marker: str, number: int | None, text: str) -> str:
    shown = "" if marker == LineKind.REMOVED.value or number is None else str(number)
    return f"{marker}{shown:>5} | {text}"
