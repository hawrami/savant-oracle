"""Cross-file bug finding on unmodified packages. The protocol, fixed before the runs, is in bench/bugs/PROTOCOL.md.

  python bench/bugs.py --conditions area rag     # small requests
  python bench/bugs.py --conditions full         # 2.2M tokens each
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from datetime import datetime, timedelta

from common import BENCH, REPOS, RESULTS, load_key, read_jsonl
from run import EXPAND, EXPAND_SCHEMA, RAG_TOKENS

from savant_oracle import prompts
from savant_oracle.client import Savant, SavantError
from savant_oracle.pack import est_tokens, pack, tree
from savant_oracle.verify import as_dicts, verify

AREAS = ["dbt-bigquery", "dbt-snowflake", "dbt-athena", "dbt-redshift"]
OUT = RESULTS / "bug_runs.jsonl"


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--conditions", nargs="+", default=["area", "rag", "full"])
    ap.add_argument("--areas", nargs="+", default=AREAS)
    ap.add_argument("--effort", default="high")
    ap.add_argument("--until", help="HH:MM: start no new request after this time")
    a = ap.parse_args()
    stop = None
    if a.until:
        now, (h, m) = datetime.now(), map(int, a.until.split(":"))
        stop = now.replace(hour=h, minute=m, second=0)
        stop += timedelta(days=stop <= now)
    load_key()
    done = {(r["area"], r["condition"], r["effort"]) for r in read_jsonl(OUT) if not r.get("error")}
    whole, savant, index = pack(REPOS["main"]), Savant(), None

    async def one(area, cond):
        nonlocal index
        if (area, cond, a.effort) in done or (stop and datetime.now() > stop):
            return
        text = prompts.BUGS.format(scope=f" in {area}/src", focus="cross-file contract mismatches")  # as oracle_find_bugs sends it
        if cond == "full":
            context = whole.text
        elif cond == "area":
            context = pack(REPOS["main"], include=[f"/{area}/src/**"]).text
        else:
            user = f"<paths>\n{tree(whole.files)}\n</paths>\n<task>\n{text}\n</task>"
            r = await savant.complete(EXPAND, user, est_tokens(len(user)), EXPAND_SCHEMA, effort="low")
            if index is None:
                from rag import Index
                index = Index(whole, BENCH / ".work/index")
            queries = json.loads(r.content)["queries"][:12]
            if len({x for x in queries if len(x) > 2}) < 12:
                raise SavantError(f"{area}: expected 12 search queries, got {queries}", "bad_queries")
            context, _ = index.retrieve(text, queries, RAG_TOKENS)
        user = context + prompts.task(text)
        rec = {"area": area, "condition": cond, "effort": a.effort, "at": int(time.time())}
        try:
            r = await savant.complete(prompts.SYSTEM, user, est_tokens(len(user)), prompts.SCHEMA, effort=a.effort,
                                      cache_key=whole.id if cond == "full" else None)
            rec |= {"prompt_tokens": r.prompt_tokens, "cached_tokens": r.cached_tokens, "completion_tokens": r.completion_tokens,
                    "seconds": round(r.seconds, 1), "queued": round(r.queued_seconds, 1), "finish": r.finish_reason}
            body = json.loads(r.content)
            good, bad = verify(body["items"], whole.files)
            rec |= {"answer": body["answer"], "uncertain": body["uncertain"], "citations": as_dicts(good), "rejected": bad}
        except (SavantError, json.JSONDecodeError, KeyError, TypeError) as e:
            rec["error"] = f"{type(e).__name__}: {e}"[:400]
        with OUT.open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        groups = len({c["group"] for c in rec.get("citations", [])})
        print(area, cond, a.effort, rec.get("error") or f"findings={groups} {rec['seconds']}s out={rec['completion_tokens']}", flush=True)

    for cond in a.conditions:
        sem = asyncio.Semaphore(1 if cond == "full" else 2)

        async def limited(area):
            async with sem:
                await one(area, cond)
        await asyncio.gather(*(limited(x) for x in a.areas))


if __name__ == "__main__":
    asyncio.run(main())
