"""Read-only search tools for the SAVANT-GREP condition.

They work on the packed copy of the repository in memory, the same files with the same redactions that FULL and RAG get.
A path from the model is only ever looked up in that table, so no tool call can reach another file, follow a symlink
(the packer leaves symlinks out) or run a program. Regular expressions run under a time limit.
"""
from __future__ import annotations

import time
from bisect import bisect_right
from collections import Counter, defaultdict

import pathspec
import regex

PAGE_CHARS = 30_000    # most text one call returns (about 10K tokens)
LINE_CHARS = 400       # longer lines are cut in search results, not in read_file
REGEX_SECONDS = 20.0   # per call, over all files
MAX_WORDS = 1000


class ToolError(ValueError):
    pass


def _fn(name, description, required, **props):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": props, "required": required, "additionalProperties": False}}}


_GLOBS = {"type": "array", "items": {"type": "string"}, "description":
          "Optional path filters in .gitignore style: \"*.go\" (any depth), \"pkg/gui/**\", \"**/src/**/*.sql\". Prefix with ! to exclude, e.g. \"!*_test.go\". Default: every file."}
_OFFSET = {"type": "integer", "description": "Skip this many results (to continue a cut-off result). Default 0."}

TOOLS = [
    _fn("list_files", "List repository files with their line counts, sorted by path.", [], globs=_GLOBS, offset=_OFFSET),
    _fn("grep", "Search the repository with a regular expression (Python/PCRE style). Modes: "
        "\"lines\" (default) gives path:line:text; \"files\" gives each matching file with its number of matches; "
        "\"count\" gives only the totals; \"unique\" gives each distinct matched text once with its number of matches, its number of files and its first location "
        "(if the pattern has a capture group, the text of group 1). \"unique\" is the quick way to collect every name of some kind.",
        ["pattern"], pattern={"type": "string"}, globs=_GLOBS,
        mode={"type": "string", "enum": ["lines", "files", "count", "unique"]},
        ignore_case={"type": "boolean"}, context={"type": "integer", "description": "Lines to show before and after each match in \"lines\" mode, 0 to 20."},
        multiline={"type": "boolean", "description": "Let a match span lines (^ and $ still match at each line, . matches newlines)."}, offset=_OFFSET),
    _fn("count_words", f"For each of up to {MAX_WORDS} exact names, count the lines that contain it as a whole word, and the files. "
        "Up to three locations are shown per name. The quick way to check which names of a long list are never used somewhere.",
        ["words"], words={"type": "array", "items": {"type": "string"}}, globs=_GLOBS,
        max_lines={"type": "integer", "description": "Only report names found on at most this many lines (0 = only names that are never found)."}, offset=_OFFSET),
    _fn("read_file", "Read part of a file. Each line starts with its number and a |.", ["path"], path={"type": "string"},
        start_line={"type": "integer"}, end_line={"type": "integer", "description": "Default: to the end. A long result is cut and says where to continue."}),
]


class Search:
    def __init__(self, files):
        self.lines = {p: f.lines for p, f in sorted(files.items())}

    def call(self, name: str, args) -> str:
        try:
            f = {"list_files": self.list_files, "grep": self.grep, "count_words": self.count_words, "read_file": self.read_file}.get(name)
            if f is None:
                raise ToolError(f"there is no tool named {name!r}")
            if not isinstance(args, dict):
                raise ToolError("the arguments must be a JSON object")
            return f(**{k: v for k, v in args.items() if v is not None})
        except ToolError as e:
            return f"Error: {e}"
        except TimeoutError:
            return f"Error: the search took longer than {REGEX_SECONDS:.0f} seconds and was stopped. Use a simpler pattern or fewer files."
        except regex.error as e:
            return f"Error: invalid regular expression: {e}"
        except (TypeError, AttributeError, ValueError) as e:
            return f"Error: invalid arguments: {e}"

    def _paths(self, globs) -> list[str]:
        globs = [globs] if isinstance(globs, str) else [str(g).removeprefix("./") for g in globs or []]
        if not globs:
            return list(self.lines)
        if all(g.startswith("!") for g in globs):
            globs = ["**", *globs]
        paths = list(pathspec.GitIgnoreSpec.from_lines(globs).match_files(self.lines))
        if not paths:
            raise ToolError("no file matches those globs. A pattern that contains a / starts at the top of the repository; use **/ for any depth, for example **/src/**")
        return sorted(paths)

    @staticmethod
    def _page(rows: list[str], offset: int, head: str) -> str:
        offset, out, size = max(0, int(offset)), [], 0
        for r in rows[offset:]:
            if out and size + len(r) > PAGE_CHARS:
                break
            out.append(r)
            size += len(r) + 1
        end = offset + len(out)
        more = f"\n[results {offset + 1} to {end} of {len(rows)}; continue with offset={end}]" if end < len(rows) else ""
        return "\n".join([head, *out]) + more

    def list_files(self, globs=None, offset=0) -> str:
        paths = self._paths(globs)
        return self._page([f"{p} ({len(self.lines[p])} lines)" for p in paths], offset, f"{len(paths)} files")

    def grep(self, pattern, globs=None, mode="lines", ignore_case=False, context=0, multiline=False, offset=0) -> str:
        if mode not in ("lines", "files", "count", "unique"):
            raise ToolError("mode must be lines, files, count or unique")
        rx = regex.compile(pattern, (regex.I if ignore_case else 0) | (regex.M | regex.S if multiline else 0))
        end = time.monotonic() + REGEX_SECONDS
        context = min(max(0, int(context)), 20)
        hits: dict[str, list[int]] = {}
        uniq: Counter = Counter()
        where, ufiles = {}, defaultdict(set)
        left = lambda: max(0.001, end - time.monotonic())  # noqa: E731
        for p in self._paths(globs):
            lines, found = self.lines[p], []
            if multiline:
                text = "\n".join(lines)
                starts = [0]
                for ln in lines:
                    starts.append(starts[-1] + len(ln) + 1)
                ms = ((bisect_right(starts, m.start()), m) for m in rx.finditer(text, timeout=left()))
            elif mode == "unique":
                ms = ((i, m) for i, ln in enumerate(lines, 1) for m in rx.finditer(ln, timeout=left()))
            else:
                ms = ((i, m) for i, ln in enumerate(lines, 1) if (m := rx.search(ln, timeout=left())))
            for i, m in ms:
                if time.monotonic() > end:
                    raise TimeoutError
                if not found or found[-1] != i:
                    found.append(i)
                if mode == "unique" and (t := (m.group(1) if rx.groups else m.group(0))):
                    t = t[:LINE_CHARS].replace("\n", "\\n")
                    uniq[t] += 1
                    ufiles[t].add(p)
                    where.setdefault(t, f"{p}:{i}")
            if found:
                hits[p] = found
            if time.monotonic() > end:
                raise TimeoutError
        n = sum(map(len, hits.values()))
        head = f"{n} matching lines in {len(hits)} files"
        if mode == "count" or not n:
            return head
        if mode == "files":
            return self._page([f"{p}: {len(v)}" for p, v in hits.items()], offset, head)
        if mode == "unique":
            return self._page([f"{t}\t{c} matches in {len(ufiles[t])} files, first at {where[t]}" for t, c in sorted(uniq.items())], offset,
                              f"{len(uniq)} distinct texts, {head}")
        rows = []
        for p, v in hits.items():
            lines, at = self.lines[p], set(v)
            if not context:
                rows += [f"{p}:{i}:{lines[i - 1][:LINE_CHARS]}" for i in v]
                continue
            shown = 0
            for i in v:  # like grep -C: overlapping blocks are merged, context lines use "-"
                a, b = max(shown + 1, i - context), min(len(lines), i + context)
                if a <= b:
                    sep = ["--"] if a > shown + 1 else []
                    rows.append("\n".join(sep + [f"{p}{':' if k in at else '-'}{k}{':' if k in at else '-'}{lines[k - 1][:LINE_CHARS]}" for k in range(a, b + 1)]))
                    shown = b
        return self._page(rows, offset, head)

    def count_words(self, words, globs=None, max_lines=None, offset=0) -> str:
        words = list(dict.fromkeys(w.strip() for w in words if w.strip()))
        if not 0 < len(words) <= MAX_WORDS:
            raise ToolError(f"give 1 to {MAX_WORDS} names")
        rx = regex.compile(r"(?<!\w)(?:" + "|".join(regex.escape(w) for w in sorted(words, key=len, reverse=True)) + r")(?!\w)")
        end = time.monotonic() + REGEX_SECONDS
        n, files, locs = Counter(), defaultdict(set), defaultdict(list)
        for p in self._paths(globs):
            for i, ln in enumerate(self.lines[p], 1):
                for w in set(rx.findall(ln, overlapped=True, timeout=max(0.001, end - time.monotonic()))):
                    n[w] += 1
                    files[w].add(p)
                    if len(locs[w]) < 3:
                        locs[w].append(f"{p}:{i}")
        keep = [w for w in words if max_lines is None or n[w] <= int(max_lines)]
        return self._page([f"{w}\t{n[w]} lines in {len(files[w])} files" + (f": {', '.join(locs[w])}" if n[w] else "") for w in keep], offset,
                          f"{len(keep)} of {len(words)} names")

    def read_file(self, path, start_line=1, end_line=None) -> str:
        path = str(path).removeprefix("./")
        if path not in self.lines:
            raise ToolError(f"{path!r} is not a file in the repository. Paths are relative to its top folder; list_files shows them.")
        lines = self.lines[path]
        a, b = max(1, int(start_line)), min(len(lines), int(end_line) if end_line is not None else len(lines))
        out, size = [], 0
        for i in range(a, b + 1):
            row = f"{i}|{lines[i - 1][:PAGE_CHARS]}"
            if out and size + len(row) > PAGE_CHARS:
                out.append(f"[stopped at line {i - 1}; continue with start_line={i}]")
                break
            out.append(row)
            size += len(row) + 1
        return "\n".join([f"{path}, {len(lines)} lines", *out])
