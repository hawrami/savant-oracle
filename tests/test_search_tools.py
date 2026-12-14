"""The benchmark's search tools must stay inside the repository, read-only and bounded in time."""
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("regex")
sys.path.insert(0, str(Path(__file__).parent.parent / "bench"))
import search_tools  # noqa: E402

from savant_oracle.pack import pack  # noqa: E402


@pytest.fixture
def search(tmp_path):
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (tmp_path / "secret.txt").write_text("outside\n")
    (root / "pkg/a.go").write_text("package a\n\nfunc Used() {}\nfunc Unused() {}\nfunc UsedTwice() { Used() }\n")
    (root / "pkg/a_test.go").write_text("package a\nvar _ = Unused\n")
    (root / "evil.txt").write_text("a" * 40 + "!\n")
    os.symlink(tmp_path / "secret.txt", root / "link.txt")
    return search_tools.Search(pack(root).files)


def test_paths_outside_are_refused(search):
    for p in ("../secret.txt", "/etc/passwd", "link.txt", "pkg/../../secret.txt", "pkg"):
        assert search.call("read_file", {"path": p}).startswith("Error:")
    assert "outside" not in search.call("grep", {"pattern": "outside"})


def test_grep_modes(search):
    assert "pkg/a.go:3:func Used() {}" in search.call("grep", {"pattern": r"^func Used\("})
    assert search.call("grep", {"pattern": "Unused", "mode": "count"}) == "2 matching lines in 2 files"
    assert search.call("grep", {"pattern": "Unused", "mode": "count", "globs": ["!*_test.go"]}) == "1 matching lines in 1 files"
    u = search.call("grep", {"pattern": r"^func (\w+)", "mode": "unique"})
    assert u.startswith("3 distinct texts") and "UsedTwice\t1 matches in 1 files, first at pkg/a.go:5" in u
    assert "pkg/a.go-2-" in search.call("grep", {"pattern": r"^func Used\(", "context": 1})
    assert search.call("grep", {"pattern": r"Used\(\) \{\}\nfunc Un", "multiline": True}).startswith("1 matching lines")


def test_count_words(search):
    out = search.call("count_words", {"words": ["Used", "Unused", "Nowhere"], "globs": ["pkg/a.go"]})
    assert "Used\t2 lines in 1 files: pkg/a.go:3, pkg/a.go:5" in out and "Nowhere\t0 lines" in out
    assert search.call("count_words", {"words": ["Used", "Nowhere"], "max_lines": 0}) == "1 of 2 names\nNowhere\t0 lines in 0 files"


def test_pages_continue_where_they_stopped(search, monkeypatch):
    monkeypatch.setattr(search_tools, "PAGE_CHARS", 30)
    assert "[stopped at line 2; continue with start_line=3]" in search.call("read_file", {"path": "pkg/a.go"})
    assert "continue with offset=1]" in search.call("grep", {"pattern": "func"})


def test_slow_regex_is_stopped(search, monkeypatch):
    monkeypatch.setattr(search_tools, "REGEX_SECONDS", 0.2)
    assert "was stopped" in search.call("grep", {"pattern": r"(a|aa)+$", "globs": ["evil.txt"]})


def test_bad_calls_return_errors(search):
    for name, args in (("rm", {}), ("grep", {"pattern": "("}), ("grep", {}), ("read_file", []), ("count_words", {"words": []}), ("grep", {"pattern": "x", "globs": ["*.zig"]})):
        assert search.call(name, args).startswith("Error:")
