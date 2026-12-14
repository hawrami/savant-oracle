"""Pools the findings of AGENT, RAG-128K and FULL into one shuffled list per area, with the condition hidden.

Writes bench/.work/blind.json (read while judging) and bench/.work/key.json (opened only after the labels are fixed).
AREA findings are numbered separately: they had been read before the pool was made.
"""
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
runs = [json.loads(x) for x in (ROOT / "results/bug_runs.jsonl").read_text().splitlines()]
rng, pool, key = random.Random(20261212), [], {}
for hidden in (True, False):
    for area in ("dbt-bigquery", "dbt-snowflake", "dbt-athena", "dbt-redshift"):
        found = []
        for r in runs:
            if r["area"] == area and r["effort"] in ("high", "default") and (r["condition"] != "area") == hidden and not r.get("error"):
                groups = {}
                for c in r["citations"]:
                    groups.setdefault(c["group"], []).append(c)
                found += [(r["condition"], g, cs) for g, cs in groups.items()]
        rng.shuffle(found)
        for n, (cond, g, cs) in enumerate(found, 1):
            i = f"{area[4].upper()}{'' if hidden else 'x'}{n}"
            key[i] = cond
            pool.append({"id": i, "area": area, "title": g, "places": [f"{c['path']}:{c['start']}-{c['end']}" for c in cs], "notes": [c["note"] for c in cs]})
(ROOT / "bench/.work/blind.json").write_text(json.dumps(pool, indent=1))
(ROOT / "bench/.work/key.json").write_text(json.dumps(key))
if len(sys.argv) > 1:
    for p in sorted((p for p in pool if p["area"] == sys.argv[1]), key=lambda p: (p["id"][1] == "x", p["places"][0])):
        print(f"## {p['id']} {p['title']}")
        for a, b in zip(p["places"], p["notes"]):
            print(f"   {a.removeprefix(p['area'] + '/src/dbt/')} | {b}")
