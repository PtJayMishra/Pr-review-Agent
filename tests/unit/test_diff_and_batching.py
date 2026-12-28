from fakes import make_file
from pr_review.agents.batching import build_batches, render_file, select_files
from pr_review.domain.diff import LineKind, parse_patch

TWO_HUNKS = """@@ -1,3 +1,4 @@ def a():
 one
-two
+TWO
+two and a half
 three
@@ -10,2 +11,2 @@
 ten
-eleven
+ELEVEN
\\ No newline at end of file"""


def test_parse_patch_tracks_both_sides():
    patch = parse_patch(TWO_HUNKS)
    assert patch.new_side() == {
        1: "one", 2: "TWO", 3: "two and a half", 4: "three", 11: "ten", 12: "ELEVEN",
    }  # fmt: skip
    removed = [line for h in patch.hunks for line in h.lines if line.kind is LineKind.REMOVED]
    assert [(line.old_line, line.text) for line in removed] == [(2, "two"), (11, "eleven")]


def test_parse_patch_survives_unusual_separators_and_marker_like_code():
    patch = parse_patch("@@ -1,1 +1,3 @@\n+a\x0cb\u2028c\n+++x;\n+-- comment")
    assert patch.new_side() == {1: "a\x0cb\u2028c", 2: "++x;", 3: "-- comment"}


def test_in_one_hunk():
    patch = parse_patch(TWO_HUNKS)
    assert patch.in_one_hunk(1, 4)
    assert not patch.in_one_hunk(4, 11)


def test_render_numbers_lines_and_never_repeats_shared_context():
    content = "\n".join(f"line {n}" for n in range(1, 41))
    file = make_file(patch=TWO_HUNKS, content=content, status="modified")
    for context in (0, 2, 3, 5, 30):
        text = "\n".join(render_file(file, context_lines=context, max_chars=100_000))
        numbers = [int(line[1:6]) for line in text.split("\n") if line[1:6].strip().isdigit()]
        assert numbers == sorted(set(numbers)), context
    assert "+    2 | TWO" in text
    assert "-      | two" in text
    assert ".   13 | line 13" in text


def test_long_file_is_split_without_losing_lines():
    patch = "@@ -0,0 +1,400 @@\n" + "\n".join(f"+value_{n} = {n}" for n in range(1, 401))
    segments = render_file(make_file(patch=patch), context_lines=0, max_chars=2_000)
    assert len(segments) > 1
    assert all(len(s) <= 2_000 and s.startswith("### File: app/db.py") for s in segments)
    joined = "\n".join(segments)
    assert all(f"| value_{n} = {n}\n" in joined + "\n" for n in range(1, 401))


def test_batches_respect_size_and_report_overflow():
    files = [make_file(f"f{n}.py") for n in range(6)]
    batches, skipped = build_batches(files, max_chars=1_000, max_batches=100, context_lines=0)
    assert not skipped
    assert sorted(p for b in batches for p in b.paths) == [f.path for f in files]
    assert all(len(b.text) <= 1_100 for b in batches)

    limited, skipped = build_batches(files, max_chars=1_000, max_batches=1, context_lines=0)
    assert len(limited) == 1
    assert set(limited[0].paths) | {s.path for s in skipped} == {f.path for f in files}


def test_select_files_gives_reasons():
    files = [
        make_file("src/a.py"),
        make_file("package-lock.json"),
        make_file("node_modules/x/index.js"),
        make_file("gone.py", status="removed"),
        make_file("logo.png", patch=None, additions=0),
        make_file("huge.py", patch=None, additions=90_000),
        make_file("gen/api.py"),
    ]
    selected, skipped = select_files(files, ["gen/*"])
    assert [f.path for f in selected] == ["src/a.py"]
    reasons = {s.path: s.reason for s in skipped}
    assert reasons["package-lock.json"] == "generated file"
    assert "deleted" in reasons["gone.py"]
    assert "binary" in reasons["logo.png"]
    assert "too large" in reasons["huge.py"]
    assert "configuration" in reasons["gen/api.py"]
