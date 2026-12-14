"""Snapshots that stay cache-friendly while the agent edits files.

A snapshot's packed text is the prompt prefix, so it must not change between calls. When files
change after a snapshot was taken, the original prefix is kept and the changed files are appended
in an <updates> section. Only when the changes grow large is a new snapshot packed.
Everything stored on disk has already been redacted.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .pack import DEFAULT_BUDGET, DEFAULT_MAX_FILE_KB, PACK_VERSION, Excluded, File, Pack, est_tokens, pack

UPDATE_LIMIT = int(os.environ.get("SAVANT_ORACLE_UPDATE_LIMIT", "150000"))  # tokens
KEEP = 20  # snapshots on disk


def default_dir() -> Path:
    base = os.environ.get("SAVANT_ORACLE_CACHE") or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "savant-oracle"
    return Path(base).expanduser()


@dataclass
class Options:
    include: list[str] | None = None
    exclude: list[str] | None = None
    force_include: list[str] | None = None
    max_file_kb: int = DEFAULT_MAX_FILE_KB
    budget: int = DEFAULT_BUDGET

    def key(self, root: Path) -> str:
        blob = json.dumps([PACK_VERSION, str(root), self.include, self.exclude, self.force_include, self.max_file_kb, self.budget])
        return hashlib.sha256(blob.encode()).hexdigest()[:16]


@dataclass
class View:
    """What one request will send: the unchanged prefix plus any updates."""
    prefix: str
    updates: str
    files: dict[str, File]  # current versions, used to verify citations
    excluded: list[Excluded]
    changed: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return self.prefix + self.updates


@dataclass
class Snapshot:
    base: Pack
    options: Options
    measured_tokens: int = 0  # usage.prompt_tokens of the first request, once there is one

    @property
    def id(self) -> str:
        return self.base.id

    @property
    def root(self) -> Path:
        return self.base.root

    @property
    def tokens(self) -> int:
        return self.measured_tokens or self.base.tokens


def diff(base: Pack, now: Pack) -> tuple[list[str], list[str]]:
    changed = sorted(k for k, f in now.files.items() if k not in base.files or base.files[k].text != f.text)
    return changed, sorted(k for k in base.files if k not in now.files)


def render_updates(now: Pack, changed: list[str], deleted: list[str]) -> str:
    if not changed and not deleted:
        return ""
    parts = ["<updates>\n"]
    if deleted:
        parts.append("<deleted>\n" + "\n".join(deleted) + "\n</deleted>\n")
    parts += [now.files[k].render() for k in changed]
    parts.append("</updates>\n")
    return "".join(parts)


class Store:
    def __init__(self, directory: Path | None = None):
        self.dir = directory or default_dir()
        self.live: dict[str, Snapshot] = {}
        self.latest: str | None = None
        self._stat: dict = {}
        self._lock = threading.Lock()

    # --- disk
    def _write(self, snap: Snapshot) -> None:
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        body = {"root": str(snap.root), "options": snap.options.__dict__, "measured_tokens": snap.measured_tokens,
                "files": {k: f.text for k, f in snap.base.files.items()},
                "redactions": {k: [[r.line, r.kind] for r in f.redactions] for k, f in snap.base.files.items() if f.redactions},
                "excluded": [[x.path, x.reason, x.bytes] for x in snap.base.excluded]}
        self._atomic(self.dir / f"{snap.id}.json.gz", gzip.compress(json.dumps(body).encode(), 3))
        self._atomic(self.dir / f"{snap.options.key(snap.root)}.ref", snap.id.encode())
        self._prune()

    def _prune(self) -> None:
        """Keep the newest snapshots only: they are copies of someone's code and should not pile up."""
        old = sorted(self.dir.glob("*.json.gz"), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP:]
        for p in old:
            p.unlink(missing_ok=True)
            p.with_name(p.name.replace(".json.gz", ".manifest.txt")).unlink(missing_ok=True)

    @staticmethod
    def _atomic(path: Path, data: bytes) -> None:
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)

    def _read(self, sid: str) -> Snapshot | None:
        from .redact import Redaction
        try:
            b = json.loads(gzip.decompress((self.dir / f"{sid}.json.gz").read_bytes()))
            files = {k: File(k, t, [Redaction(*r) for r in b["redactions"].get(k, [])]) for k, t in b["files"].items()}
            snap = Snapshot(Pack(Path(b["root"]), files, [Excluded(*x) for x in b["excluded"]]), Options(**b["options"]),
                            b["measured_tokens"])
        except (OSError, ValueError, KeyError, TypeError, EOFError):
            return None
        return snap if snap.id == sid else None  # written by another version, or damaged

    def manifest_path(self, snap: Snapshot) -> Path:
        """A plain-text list of everything excluded or redacted, for when the tool output has to summarise."""
        p = self.dir / f"{snap.id}.manifest.txt"
        lines = [f"excluded\t{x.reason}\t{x.path}" for x in snap.base.excluded]
        lines += [f"redacted\t{r.kind}\t{f.path}:{r.line}" for f in snap.base.files.values() for r in f.redactions]
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._atomic(p, ("\n".join(lines) + "\n").encode("utf-8", "surrogateescape"))
        return p

    # --- use
    def _pack(self, root: Path, o: Options) -> Pack:
        return pack(root, o.include, o.exclude, o.force_include, o.budget, o.max_file_kb, _stat_cache=self._stat)

    def load(self, root: str | Path, options: Options | None = None, refresh: bool = False) -> Snapshot:
        """The snapshot for this tree. Reuses the previous one, and its cached prefix, when changes are small."""
        root, o = Path(root).expanduser().resolve(), options or Options()
        with self._lock:
            now = self._pack(root, o)
            snap = None
            if not refresh:
                try:
                    sid = (self.dir / f"{o.key(root)}.ref").read_text()
                    snap = self.live.get(sid) or self._read(sid)
                except OSError:
                    pass
                if snap and self._too_far(snap.base, now, o):
                    snap = None
            if snap is None:
                snap = Snapshot(now, o)
                self._write(snap)
            self.live[snap.id] = snap
            self.latest = snap.id
            return snap

    def get(self, sid: str) -> Snapshot | None:
        snap = self.live.get(sid) or (self._read(sid) if sid.isalnum() else None)
        if snap:
            self.live[sid] = snap
        return snap

    @staticmethod
    def _too_far(base: Pack, now: Pack, o: Options) -> bool:
        changed, deleted = diff(base, now)
        size = est_tokens(len(render_updates(now, changed, deleted)))
        return size > min(UPDATE_LIMIT, max(8000, base.tokens // 10)) or base.tokens + size > o.budget

    def view(self, snap: Snapshot) -> tuple[Snapshot, View]:
        """The current working tree as prefix + updates. May return a new snapshot if too much changed."""
        with self._lock:
            now = self._pack(snap.root, snap.options)
            if self._too_far(snap.base, now, snap.options):
                snap = Snapshot(now, snap.options)
                self._write(snap)
                self.live[snap.id] = snap
                self.latest = snap.id
            changed, deleted = diff(snap.base, now)
            return snap, View(snap.base.text, render_updates(now, changed, deleted), now.files, now.excluded, changed, deleted)

    def record_tokens(self, snap: Snapshot, measured: int) -> None:
        if measured and not snap.measured_tokens:
            snap.measured_tokens = measured
            with self._lock:
                self._write(snap)
