"""Static index of the benchmark repo used to derive ground truth. Never calls a model."""
from __future__ import annotations

import ast
import re
import subprocess
from collections import defaultdict
from functools import cached_property
from pathlib import Path

ADAPTERS = ["default", "postgres", "redshift", "snowflake", "bigquery", "spark", "athena", "databricks", "lakecompute"]


class Repo:
    def __init__(self, root):
        self.root = Path(root)
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True).stdout
        self.paths = sorted(p for p in out.decode().split("\0") if p and (self.root / p).is_file())
        self.text = {}
        for p in self.paths:
            raw = (self.root / p).read_bytes()
            if b"\0" not in raw[:8192]:
                self.text[p] = raw.decode("utf-8", "replace")

    def grep(self, pattern, paths=r".", flags=0):
        """[(path, line, text)] for a regex, like grep -nE."""
        rx, pr = re.compile(pattern, flags), re.compile(paths)
        return [(p, i, ln) for p, t in self.text.items() if pr.search(p)
                for i, ln in enumerate(t.split("\n"), 1) if rx.search(ln)]

    def line_of(self, path, pos):
        return self.text[path].count("\n", 0, pos) + 1

    @cached_property
    def templates(self):
        """Files that can hold Jinja: .sql, and .py because test projects embed templates in strings."""
        return [p for p in self.text if p.endswith((".sql", ".py", ".yml", ".yaml", ".md"))]

    @cached_property
    def macros(self):
        """name -> [(path, line, [params])] for real macro files (src .sql only)."""
        d = defaultdict(list)
        rx = re.compile(r"\{%-?\s*macro\s+([A-Za-z_0-9]+)\s*(\((.*?)\))?\s*-?%\}", re.S)
        for p, t in self.text.items():
            if p.endswith(".sql") and "/src/" in p:
                for m in rx.finditer(t):
                    params = [re.split(r"[=:]", x)[0].strip() for x in split_args(m.group(3) or "")]
                    d[m.group(1)].append((p, self.line_of(p, m.start()), [x for x in params if x]))
        return d

    @cached_property
    def dispatches(self):
        """dispatched name -> [(path, line)]"""
        d = defaultdict(list)
        rx = re.compile(r"adapter\.dispatch\(\s*(?:macro_name\s*=\s*)?['\"]([A-Za-z_0-9]+)['\"]", re.S)
        for p in self.templates:
            for m in rx.finditer(self.text[p]):
                d[m.group(1)].append((p, self.line_of(p, m.start())))
        return d

    @cached_property
    def trees(self):
        d = {}
        for p, t in self.text.items():
            if p.endswith(".py"):
                try:
                    d[p] = ast.parse(t)
                except SyntaxError:
                    pass
        return d

    @cached_property
    def available(self):
        """@available methods in src: [(name, path, decorator_line, def_line, class)]"""
        out = []
        for p, tree in self.trees.items():
            if "/src/" not in p:
                continue
            for cls in ast.walk(tree):
                if isinstance(cls, ast.ClassDef):
                    for fn in cls.body:
                        if isinstance(fn, ast.FunctionDef):
                            for dec in fn.decorator_list:
                                if re.match(r"available\b", ast.unparse(dec)):
                                    out.append((fn.name, p, dec.lineno, fn.lineno, cls.name))
        return out


def split_args(s):
    out, depth, cur = [], 0, ""
    for c in s:
        if c in "([{":
            depth += 1
        if c in ")]}":
            depth -= 1
        if c == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += c
    return [x for x in out + [cur] if x.strip()]


def strip_comments(path, text):
    """Blank out comments and docstrings, keeping line numbers."""
    blank = lambda m: re.sub(r"[^\n]", " ", m.group())  # noqa: E731
    if path.endswith(".sql"):
        text = re.sub(r"\{#.*?#\}|/\*.*?\*/", blank, text, flags=re.S)
        return re.sub(r"(?m)^\s*--.*$", blank, text)
    if path.endswith(".py"):
        lines = text.split("\n")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return text
        for n in ast.walk(tree):
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
                for i in range(n.lineno - 1, n.end_lineno):
                    lines[i] = ""
        return "\n".join("" if ln.lstrip().startswith("#") else ln for ln in lines)
    return text
