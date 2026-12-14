"""MCP server (stdio). Read-only: it reads the repository and asks Savant. It never runs or edits anything."""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import prompts
from .cache import Options, Snapshot, Store, View
from .client import Savant, SavantError
from .pack import RepoTooLarge, est_tokens
from .redact import redact
from .verify import as_dicts, uncited_mentions, verify

Effort = Literal["low", "high", "max"]
MAX_LISTED = 60  # excluded files named in a tool result; the manifest file always has all of them

mcp = FastMCP("savant-oracle", instructions="""\
Answers questions about a WHOLE repository in one request to SubQ Savant (up to ~3.6M tokens) and returns file:line
citations that were checked against the files. Use it for an answer in one call, or as a second opinion, when the answer may
be spread over many files or reached indirectly: before a rename or signature change, for config/column/flag flow across
languages, for "which X have no Y", and before claiming that nothing else depends on something. It can miss places: searching
yourself is faster and, for complete lists, usually finds more. Use grep and file reads for known names and single files.
Text files of the repository are sent to api.subq.ai with detected secrets masked. Answers describe the working tree
at the time of the call. The first call on a repository is slower; later calls reuse a cached prefix.""")
store = Store()
savant = Savant()
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)


def _root(path: str | None) -> Path:
    raw = path or os.environ.get("SAVANT_ORACLE_ROOT") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    root = Path(raw).expanduser().resolve()
    if not root.is_dir():
        raise ToolError(f"Not a directory: {root}")
    if root == Path.home().resolve() or root == Path(root.anchor):
        raise ToolError(f"Refusing to pack {root}: pass the path of one repository instead.")
    return root


def _exclusions(excluded: list, manifest: Path | None) -> dict[str, Any]:
    by = Counter(x.reason for x in excluded)
    quiet = {"outside include patterns", "matched exclude patterns"}  # the caller asked for these
    named = [x for x in excluded if x.reason not in quiet]
    out: dict[str, Any] = {"count": len(excluded), "by_reason": dict(by.most_common()),
                           "files": [f"{x.path} ({x.reason})" for x in named[:MAX_LISTED]]}
    if len(excluded) > len(out["files"]):
        out["not_listed"] = len(excluded) - len(out["files"])
        out["full_list"] = str(manifest) if manifest else "call oracle_load"
    return out


async def _load(root: Path, options: Options | None = None, refresh: bool = False) -> Snapshot:
    try:
        return await asyncio.to_thread(store.load, root, options, refresh)
    except RepoTooLarge as e:
        raise ToolError(str(e)) from None
    except (OSError, ValueError) as e:
        raise ToolError(f"Could not pack {root}: {e}") from None


@contextlib.asynccontextmanager
async def _progress(ctx: Context | None):
    """Progress notes every 10s, so clients show activity and do not time out on a long read."""
    t0, state = time.monotonic(), {"msg": "reading the repository"}

    async def note(msg: str):
        state["msg"] = msg
        if ctx:
            with contextlib.suppress(Exception):
                await ctx.report_progress(time.monotonic() - t0, None, msg)

    async def beat():
        while True:
            await asyncio.sleep(10)
            await note(state["msg"])
    task = asyncio.create_task(beat())
    try:
        yield note
    finally:
        task.cancel()


async def _ask(text: str, snapshot_id: str | None, path: str | None, effort: Effort, ctx: Context | None,
               names_from: str = "") -> dict[str, Any]:
    text, masked = redact(text)  # questions and diffs can carry secrets too
    async with _progress(ctx) as note:
        if snapshot_id:
            snap = await asyncio.to_thread(store.get, snapshot_id)
            if not snap:
                raise ToolError(f"Unknown snapshot_id {snapshot_id!r}. Call oracle_load first, or leave snapshot_id out.")
        elif path is None and store.latest:
            snap = store.live[store.latest]
        else:
            snap = await _load(_root(path))
        try:
            snap, view = await asyncio.to_thread(store.view, snap)
        except (RepoTooLarge, OSError, ValueError) as e:
            raise ToolError(f"Could not read {snap.root}: {e}") from None
        user = view.text + prompts.task(text)
        est = est_tokens(len(user))
        await note(f"Savant is reading {len(view.files):,} files (~{est:,} tokens)")
        try:
            r = await savant.complete(prompts.SYSTEM, user, est, prompts.SCHEMA, effort=effort, cache_key=snap.id, on_status=note)
        except SavantError as e:
            hint = (" The repository is larger than estimated: load it again with `include` patterns or a smaller budget."
                    if e.code == "context_length_exceeded" else "")
            raise ToolError(f"{e}{hint}") from None
    try:
        body = json.loads(r.content)
        items = body["items"]
    except (json.JSONDecodeError, KeyError, TypeError):
        why = "ran out of output tokens before answering. Ask something narrower, or use effort=\"low\"" if r.finish_reason == "length" \
            else "returned an answer that is not valid JSON; try again"
        raise ToolError(f"Savant {why}.") from None
    if not view.updates:
        await asyncio.to_thread(store.record_tokens, snap, r.prompt_tokens)
    out = _result(snap, view, body, *(checked := verify(items, view.files)), r, len(masked))
    if names_from and (missed := await asyncio.to_thread(uncited_mentions, names_from, view.files, checked[0])):
        out["uncited_mentions"] = missed | {"note": "From a plain text search for names in your request, not from Savant. The answer does "
                                                   "not cite these lines: check them before you act."}
    return out


def _result(snap: Snapshot, view: View, body: dict, good: list, bad: list, r, masked: int) -> dict[str, Any]:
    out: dict[str, Any] = {
        "answer": body.get("answer", ""),
        "citations": as_dicts(good),
        "uncertain": body.get("uncertain", ""),
        "rejected_citations": {"count": len(bad), "items": bad},
        "coverage": {"snapshot_id": snap.id, "repository": str(snap.root), "files_read": len(view.files),
                     "excluded": _exclusions(view.excluded, None),
                     "files_changed_since_snapshot": len(view.changed) + len(view.deleted)},
        "usage": {"input_tokens": r.prompt_tokens, "cached_tokens": r.cached_tokens, "output_tokens": r.completion_tokens,
                  "seconds": round(r.seconds, 1), "waited_for_rate_limit_seconds": round(r.queued_seconds, 1)},
    }
    warnings = []
    if bad:
        warnings.append(f"{len(bad)} citation(s) did not match the files and were removed. Statements in `answer` that rest only on "
                        "them are unverified.")
    if r.finish_reason == "length":
        warnings.append("The output limit was reached, so the list may be incomplete.")
    if masked:
        warnings.append(f"{masked} secret(s) in your request were masked before sending.")
    if warnings:
        out["warnings"] = warnings
    return out


@mcp.tool(annotations=READ_ONLY)
async def oracle_load(path: str | None = None, include: list[str] | None = None, exclude: list[str] | None = None,
                      force_include: list[str] | None = None, refresh: bool = False, warm: bool = False,
                      ctx: Context | None = None) -> dict[str, Any]:
    """Pack a repository and report its size and everything left out. Optional: the other tools load the project by themselves.

    Use it to check what would be sent, to limit a huge repository, or to point at another directory.
    Nothing leaves the machine unless warm=true.

    Args:
        path: Repository directory. Defaults to the current project.
        include: Only pack files matching these .gitignore-style patterns, e.g. ["src/**", "*.sql"].
        exclude: Skip files matching these patterns.
        force_include: Pack these even if they look generated, vendored, minified or too large. Credential files and binaries stay out.
        refresh: Pack from scratch instead of appending changes to the previous snapshot (the next call will be slower).
        warm: Send the snapshot to Savant now, so the next question is fast.
    """
    root = _root(path)
    snap = await _load(root, Options(include or None, exclude or None, force_include or None), refresh)
    manifest = await asyncio.to_thread(store.manifest_path, snap)
    redacted = [f"{f.path}:{x.line} ({x.kind})" for f in snap.base.files.values() for x in f.redactions]
    out: dict[str, Any] = {
        "snapshot_id": snap.id, "repository": str(root), "files": len(snap.base.files), "tokens": snap.tokens,
        "tokens_are": "measured" if snap.measured_tokens else "estimated",
        "excluded": _exclusions(snap.base.excluded, manifest),
        "redacted": {"count": len(redacted), "places": redacted[:MAX_LISTED]},
    }
    if len(redacted) > MAX_LISTED:
        out["redacted"] |= {"not_listed": len(redacted) - MAX_LISTED, "full_list": str(manifest)}
    if warm:
        res = await _ask("Reply with no items and the single word ready as the answer.", snap.id, None, "low", ctx)
        out |= {"tokens": res["usage"]["input_tokens"], "tokens_are": "measured", "warm_seconds": res["usage"]["seconds"]}
    return out


@mcp.tool(annotations=READ_ONLY)
async def oracle_ask(question: str, snapshot_id: str | None = None, path: str | None = None, effort: Effort = "high",
                     ctx: Context | None = None) -> dict[str, Any]:
    """Ask anything about the whole repository and get an answer with verified file:line citations.

    Best for questions whose evidence is spread out or whose answer is a complete set: "every place X is read",
    "which Y have no Z", "is anything still using W".

    Args:
        question: One self-contained question. Name the scope if it matters (e.g. "ignore tests").
        snapshot_id: From oracle_load. Defaults to the last one loaded, or the current project.
        path: Repository directory, if not the current project.
        effort: low for quick lookups, high by default, max for the hardest questions.
    """
    return await _ask(prompts.ASK.format(question=question), snapshot_id, path, effort, ctx, question)


@mcp.tool(annotations=READ_ONLY)
async def oracle_trace(entity: str, snapshot_id: str | None = None, path: str | None = None, effort: Effort = "high",
                       ctx: Context | None = None) -> dict[str, Any]:
    """Follow a symbol, column, config key, env var or table through the whole repository, across languages.

    Returns every definition, write, transform, pass and read in flow order, including renamed and string-built uses.

    Args:
        entity: What to trace, with enough context to identify it, e.g. "the `retries` setting in deploy.yml".
        snapshot_id: From oracle_load. Defaults to the last one loaded, or the current project.
        path: Repository directory, if not the current project.
        effort: low, high (default) or max.
    """
    return await _ask(prompts.TRACE.format(entity=entity), snapshot_id, path, effort, ctx, entity)


@mcp.tool(annotations=READ_ONLY)
async def oracle_impact(change: str, snapshot_id: str | None = None, path: str | None = None, effort: Effort = "high",
                        ctx: Context | None = None) -> dict[str, Any]:
    """Before a rename, signature change or removal: list everything that must change with it or would break.

    Call it before editing. Covers names built from strings, templates, SQL, config, overrides, mocks, tests and docs,
    grouped as must-change, test, doc or check.

    Args:
        change: A plain description or a unified diff of the intended change.
        snapshot_id: From oracle_load. Defaults to the last one loaded, or the current project.
        path: Repository directory, if not the current project.
        effort: low, high (default) or max.
    """
    return await _ask(prompts.IMPACT.format(change=change), snapshot_id, path, effort, ctx, change)


@mcp.tool(annotations=READ_ONLY)
async def oracle_find_bugs(scope: str | None = None, focus: str | None = None, snapshot_id: str | None = None,
                           path: str | None = None, effort: Effort = "high", ctx: Context | None = None) -> dict[str, Any]:
    """Look for defects that only show when files are compared, such as a producer and consumer that disagree.

    A slow second opinion (10 to 28 minutes): review the code yourself first, which finds more. Findings are ranked; each
    citation's `group` is "<severity>: <title>". Treat them as leads to confirm: in our test about 4 in 10 did not matter or were wrong.

    Args:
        scope: Where to look, e.g. "src/billing" or "the export pipeline". Evidence may come from anywhere.
        focus: What to look for. Defaults to cross-file contract mismatches.
        snapshot_id: From oracle_load. Defaults to the last one loaded, or the current project.
        path: Repository directory, if not the current project.
        effort: low, high (default) or max.
    """
    text = prompts.BUGS.format(scope=f" in {scope}" if scope else " anywhere in the repository",
                               focus=focus or "cross-file contract mismatches")
    return await _ask(text, snapshot_id, path, effort, ctx)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
