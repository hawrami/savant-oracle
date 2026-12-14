"""The retrieval baseline: what a careful short-context setup would do.

- code-aware chunks: Python split on AST functions/classes, SQL on Jinja macros, the rest on size
- hybrid ranking: BM25 over whole and split identifiers, plus jina-embeddings-v2-base-code
- query expansion: the same Savant model sees the question and the repo's file tree and writes search queries
- reciprocal-rank fusion over every (query, ranker) pair, then fill the token budget with the best chunks
- chunks are merged per file and printed with their real line numbers, in the same format as the full pack
"""
from __future__ import annotations

import ast
import gc
import hashlib
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from savant_oracle.pack import CHARS_PER_TOKEN, Pack, tree

MODEL = "jinaai/jina-embeddings-v2-base-code"
MAX_LINES, OVERLAP = 60, 6


@dataclass
class Chunk:
    path: str
    start: int
    end: int
    text: str
    title: str


def _windows(a: int, b: int):
    while a <= b:
        e = min(b, a + MAX_LINES - 1)
        yield a, e
        if e == b:
            return
        a = e + 1 - OVERLAP


def _spans(path: str, lines: list[str]) -> list[tuple[int, int, str]]:
    n = len(lines)
    marks: list[tuple[int, str]] = []
    if path.endswith(".py"):
        try:
            t = ast.parse("\n".join(lines))
        except SyntaxError:
            t = None
        if t:
            def visit(body, prefix):
                for x in body:
                    if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        first = min([x.lineno] + [d.lineno for d in x.decorator_list])
                        marks.append((first, prefix + x.name))
                        if isinstance(x, ast.ClassDef):
                            visit(x.body, prefix + x.name + ".")
            visit(t.body, "")
    elif path.endswith(".sql"):
        for i, ln in enumerate(lines, 1):
            if m := re.search(r"\{%-?\s*(?:macro|materialization|test)\s+([\w]+)", ln):
                marks.append((i, m.group(1)))
    elif path.endswith(".go"):  # top-level declarations, with the comment block directly above them
        for i, ln in enumerate(lines, 1):
            if m := re.match(r"(?:func\s+(?:\([^)]*?\*?(\w+)(?:\[[^\]]*\])?\)\s*)?(\w+)|(?:type|var|const)\s+(\w+|\())", ln):
                while i > 1 and lines[i - 2].startswith("//"):
                    i -= 1
                marks.append((i, ".".join(x for x in m.groups() if x and x != "(")))
    elif path.endswith((".md", ".yml", ".yaml", ".toml")):
        marks = [(i, ln.strip("# ")) for i, ln in enumerate(lines, 1) if re.match(r"#{1,3} ", ln)]
    out = []
    marks = [(1, "")] + [m for m in sorted(set(marks)) if m[0] > 1] if not marks or marks[0][0] != 1 else sorted(set(marks))
    for (a, title), nxt in zip(marks, [m[0] for m in marks[1:]] + [n + 1]):
        out += [(x, y, title) for x, y in _windows(a, nxt - 1)]
    # glue very small neighbours together so one-line functions do not become useless chunks
    glued: list[tuple[int, int, str]] = []
    for a, b, title in out:
        if glued and b - glued[-1][0] < 25 and glued[-1][1] + 1 == a:
            glued[-1] = (glued[-1][0], b, (glued[-1][2] + " " + title).strip())
        else:
            glued.append((a, b, title))
    return glued


def chunk(p: Pack) -> list[Chunk]:
    out = []
    for path, f in sorted(p.files.items()):
        lines = f.lines
        for a, b, title in _spans(path, lines):
            text = "\n".join(lines[a - 1:b])
            if text.strip():
                out.append(Chunk(path, a, b, text, title))
    return out


def terms(s: str) -> list[str]:
    out = []
    for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]*|\d+", s):
        out.append(w.lower())
        parts = [x.lower() for x in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", w)]
        if len(parts) > 1:
            out += parts
    return out


class Index:
    def __init__(self, p: Pack, cache_dir: Path):
        self.pack = p
        self.chunks = chunk(p)
        docs = [terms(f"{c.path} {c.title} {c.text}") for c in self.chunks]
        self.len = np.array([len(d) for d in docs], dtype=np.float32)
        self.post: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, d in enumerate(docs):
            for w, n in Counter(d).items():
                self.post[w].append((i, n))
        self.cache_dir = cache_dir
        self.vec = self._embed_docs(cache_dir)
        self._release()

    # --- embeddings, cached on disk by content hash
    def _model(self):
        if not hasattr(self, "_m"):
            from fastembed import TextEmbedding
            self._m = TextEmbedding(MODEL, threads=2)
        return self._m

    def _release(self):
        """Free the model, which is by far the largest thing in memory."""
        self.__dict__.pop("_m", None)
        gc.collect()

    def prepare(self, texts: list[str]) -> None:
        """Embed all queries in one go, keep them on disk, then free the model."""
        f = self.cache_dir / "queries.npz"
        self.qvec = dict(np.load(f)) if f.exists() else {}
        todo = [t for t in dict.fromkeys(texts) if hashlib.sha1(t.encode()).hexdigest() not in self.qvec]
        if todo:
            for t, v in zip(todo, self._model().query_embed(todo)):
                self.qvec[hashlib.sha1(t.encode()).hexdigest()] = np.asarray(v, dtype=np.float32)
            np.savez(f, **self.qvec)
            self._release()

    def _embed_docs(self, cache_dir: Path) -> np.ndarray:
        cache_dir.mkdir(parents=True, exist_ok=True)
        f = cache_dir / "embeddings.npz"
        store = dict(np.load(f)) if f.exists() else {}
        texts = [f"{c.path} {c.title}\n{c.text}"[:4000] for c in self.chunks]
        keys = [hashlib.sha1(t.encode()).hexdigest() for t in texts]
        todo = sorted({k: t for k, t in zip(keys, texts) if k not in store}.items(), key=lambda x: len(x[1]))
        for i in range(0, len(todo), 400):
            part = todo[i:i + 400]
            for (k, _), v in zip(part, self._model().embed([t for _, t in part], batch_size=8)):
                store[k] = np.asarray(v, dtype=np.float32)
            tmp = f.with_suffix(".tmp.npz")
            np.savez(tmp, **store)
            tmp.replace(f)
            print(f"  embedded {min(i + 400, len(todo))}/{len(todo)}", flush=True)
        out = cache_dir / f"vectors-{hashlib.sha1(''.join(keys).encode()).hexdigest()[:12]}.npy"
        if not out.exists():
            m = np.stack([store[k] for k in keys])
            np.save(out, m / np.linalg.norm(m, axis=1, keepdims=True))
        return np.load(out, mmap_mode="r")

    def bm25(self, q: str, k1=1.2, b=0.75) -> np.ndarray:
        s = np.zeros(len(self.chunks), dtype=np.float32)
        avg = self.len.mean()
        for w in set(terms(q)):
            post = self.post.get(w)
            if not post:
                continue
            idf = math.log(1 + (len(self.chunks) - len(post) + 0.5) / (len(post) + 0.5))
            for i, n in post:
                s[i] += idf * n * (k1 + 1) / (n + k1 * (1 - b + b * self.len[i] / avg))
        return s

    def dense(self, q: str) -> np.ndarray:
        v = self.qvec[hashlib.sha1(q.encode()).hexdigest()]
        return self.vec @ (v / np.linalg.norm(v))

    def retrieve(self, question: str, queries: list[str], budget_tokens: int) -> tuple[str, dict]:
        """Best chunks that fit, rendered like the full pack."""
        self.prepare([question] + queries)
        score = np.zeros(len(self.chunks))
        for j, q in enumerate([question] + queries):
            for s in (self.bm25(q), self.dense(q)):
                order = np.argsort(-s)[:1500]
                w = 2.0 if j == 0 else 1.0  # the question itself counts double
                for rank, i in enumerate(order):
                    if s[i] > 0:
                        score[i] += w / (60 + rank)
        keep: dict[str, set[int]] = defaultdict(set)
        used, limit, n = 0, int(budget_tokens * CHARS_PER_TOKEN), 0
        for i in np.argsort(-score):
            if score[i] <= 0:
                break
            c = self.chunks[i]
            new = set(range(c.start, c.end + 1)) - keep[c.path]
            lines = self.pack.files[c.path].lines
            cost = sum(len(lines[x - 1]) + len(str(x)) + 2 for x in new) + (0 if keep[c.path] else 2 * len(c.path) + 35)
            if used + cost > limit:
                break
            keep[c.path] |= new
            used += cost
            n += 1
        keep = {k: v for k, v in keep.items() if v}
        out = ["<repository>\n<note>Only the excerpts most relevant to the task were retrieved. Files may be partial; "
               "line numbers are the real ones.</note>\n<tree>\n", tree(keep), "\n</tree>\n"]
        for path in sorted(keep):
            lines = self.pack.files[path].lines
            out.append(f'<file path="{path}">\n' + "".join(f"{i}|{lines[i - 1]}\n" for i in sorted(keep[path])) + "</file>\n")
        out.append("</repository>\n")
        return "".join(out), {"chunks": n, "files": len(keep), "lines": {k: sorted(v) for k, v in keep.items()}}
