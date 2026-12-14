"""How much of the truth does retrieval even put in front of the model? No model writes an answer here.

  python bench/retrieval.py

Uses the search queries saved by run.py (results/rag_queries.json). Writes results/retrieval.json.
"""
import json

from common import BENCH, REPOS, RESULTS, questions, task_text
from rag import Index

from savant_oracle.pack import pack

BUDGETS = (32_000, 64_000, 128_000, 256_000, 500_000, 1_000_000)
saved = json.loads((RESULTS / "rag_queries.json").read_text())
out = {}
for repo in ("main", "confirm"):
    qs = [q for q in questions() if q.get("repo", "main") == repo and q["id"] in saved]
    if not qs:
        continue
    p = pack(REPOS[repo])
    index = Index(p, BENCH / ".work/index")
    index.prepare([x for q in qs for x in [task_text(q), *saved[q["id"]]]])
    for q in qs:
        row = {}
        for b in BUDGETS:
            lines = {k: set(v) for k, v in index.retrieve(task_text(q), saved[q["id"]], b)[1]["lines"].items()}
            hit = [any(lines.get(s["path"], set()) & set(range(s["start"], s["end"] + 1)) for s in t["any"]) for t in q["truth"]]
            row[b] = sum(hit) / len(hit)
        out[q["id"]] = row
for kind in sorted({i[0] for i in out}):
    rows = [v for k, v in out.items() if k[0] == kind]
    print(kind, len(rows), " ".join(f"{b // 1000}K={100 * sum(r[b] for r in rows) / len(rows):.0f}%" for b in BUDGETS))
(RESULTS / "retrieval.json").write_text(json.dumps(out, indent=1))
