"""Run FULL and RAG-128K over the question set.

  SUBQ_API_KEY=... python bench/run.py --conditions rag full --repeats 3

Appends one JSON line per call to results/runs.jsonl and skips calls already there.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from datetime import datetime, timedelta

from common import BENCH, REPOS, RESULTS, load_key, questions, read_jsonl, task_text

from savant_oracle import prompts
from savant_oracle.client import Savant, SavantError
from savant_oracle.pack import est_tokens, pack
from savant_oracle.verify import as_dicts, verify

BUDGETS = {"rag": 128_000, "rag500": 500_000}
RAG_TOKENS = BUDGETS["rag"]
EXPAND = """You write search queries for a code search engine that combines BM25 over identifiers with semantic embeddings.
Below are the file paths of a repository and a task someone must answer completely from search results alone.
Write 12 diverse queries that together would surface every relevant place: exact identifiers, likely call syntax, related
helper names, config keys, names built from parts, and short natural-language descriptions, across languages and packages."""
EXPAND_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["queries"],
                 "properties": {"queries": {"type": "array", "items": {"type": "string"}}}}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--conditions", nargs="+", default=["rag", "full"])
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--ids", nargs="+", help="question ids or type letters")
    ap.add_argument("--effort", default="high")
    ap.add_argument("--warm", action="store_true", help="the prefix is already cached: do not send the first request alone")
    ap.add_argument("--parallel", type=int, help="requests at a time (default: 2 full, 4 rag)")
    ap.add_argument("--until", help="HH:MM: start no new request after this time")
    a = ap.parse_args()
    stop = None
    if a.until:
        now, (h, m) = datetime.now(), map(int, a.until.split(":"))
        stop = now.replace(hour=h, minute=m, second=0)
        stop += timedelta(days=stop <= now)
    load_key()
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / "runs.jsonl"
    done = {(r["id"], r["condition"], r["effort"], r["repeat"]) for r in read_jsonl(out) if not r.get("error")}
    packs = {k: pack(v) for k, v in REPOS.items() if any(q.get("repo", "main") == k for q in questions(a.ids))}
    savant = Savant()
    qfile = RESULTS / "rag_queries.json"
    expanded = json.loads(qfile.read_text()) if qfile.exists() else {}
    indexes = {}

    async def expand(q):
        if q["id"] not in expanded:
            from savant_oracle.pack import tree
            p = packs[q.get("repo", "main")]
            user = f"<paths>\n{tree(p.files)}\n</paths>\n<task>\n{task_text(q)}\n</task>"
            r = await savant.complete(EXPAND, user, est_tokens(len(user)), EXPAND_SCHEMA, effort="low")
            got = json.loads(r.content)["queries"][:12]
            if len({x for x in got if len(x) > 4}) < 12:  # W2 once got the placeholders "q1" and "q2", see the README's fine print
                raise SavantError(f"{q['id']}: expected 12 search queries, got {got}", "bad_queries")
            expanded[q["id"]] = got
            qfile.write_text(json.dumps(expanded, indent=1))
        return expanded[q["id"]]

    async def one(q, cond, rep):
        if (q["id"], cond, a.effort, rep) in done or (stop and datetime.now() > stop):
            return
        repo = q.get("repo", "main")
        p = packs[repo]
        info = {}
        if cond == "full":
            context = p.text
        else:
            queries = await expand(q)
            context, info = indexes[repo].retrieve(task_text(q), queries, BUDGETS[cond])
            # how much of the truth was even retrievable: separates ranking misses from reading misses
            seen = {k: set(v) for k, v in info.pop("lines").items()}
            hit = [any(any(i in seen.get(s["path"], ()) for i in range(s["start"], s["end"] + 1)) for s in t["any"]) for t in q["truth"]]
            info["truth_in_context"] = sum(hit)
        user = context + prompts.task(task_text(q))
        rec = {"id": q["id"], "type": q["type"], "condition": cond, "effort": a.effort, "repeat": rep, "at": int(time.time()), **info}
        try:
            r = await savant.complete(prompts.SYSTEM, user, est_tokens(len(user)), prompts.SCHEMA, effort=a.effort,
                                      cache_key=p.id if cond == "full" else None)
            if r.finish_reason == "length":
                rec |= {"seconds": round(r.seconds, 1), "completion_tokens": r.completion_tokens}
                raise SavantError("output limit reached", "length")
            body = json.loads(r.content)
            good, bad = verify(body["items"], p.files)
            rec |= {"prompt_tokens": r.prompt_tokens, "cached_tokens": r.cached_tokens, "completion_tokens": r.completion_tokens,
                    "reasoning_tokens": r.reasoning_tokens, "seconds": round(r.seconds, 1), "ttft": round(r.first_token_seconds, 1),
                    "queued": round(r.queued_seconds, 1), "attempts": r.attempts, "finish": r.finish_reason,
                    "answer": body["answer"], "uncertain": body["uncertain"], "raw_items": len(body["items"]),
                    "citations": as_dicts(good), "rejected": bad}
        except (SavantError, json.JSONDecodeError, KeyError) as e:
            rec["error"] = f"{type(e).__name__}: {e}"[:400]
        with out.open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(q["id"], cond, rep, rec.get("error") or f"items={rec['raw_items']} rejected={len(rec['rejected'])} "
              f"in={rec['prompt_tokens']} cached={rec['cached_tokens']} {rec['seconds']}s", flush=True)

    qs = questions(a.ids)
    for rep in range(a.repeats):
        for cond in a.conditions:
            for repo in packs:
                batch = [q for q in qs if q.get("repo", "main") == repo]
                if cond == "full" and batch and not a.warm:  # one call first, so the rest find a warm prefix
                    await one(batch[0], cond, rep)
                    batch = batch[1:]
                todo = [q for q in batch if (q["id"], cond, a.effort, rep) not in done]
                if cond in BUDGETS and todo:  # write and embed every query first, so the embedding model is loaded once and then freed
                    from rag import Index
                    queries = await asyncio.gather(*(expand(q) for q in todo))
                    indexes.clear()
                    indexes[repo] = Index(packs[repo], BENCH / ".work/index")
                    indexes[repo].prepare([x for q, e in zip(todo, queries) for x in [task_text(q), *e]])
                sem = asyncio.Semaphore(a.parallel or {"full": 2, "rag": 4}.get(cond, 2))

                async def limited(q):
                    async with sem:
                        await one(q, cond, rep)
                await asyncio.gather(*(limited(q) for q in batch))


if __name__ == "__main__":
    asyncio.run(main())
