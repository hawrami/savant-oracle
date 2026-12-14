"""Counts the graded findings of the bug-finding test.

  python bench/bugs/grade.py            # prints the tables from bench/bugs/findings.yaml
"""
import collections
import json
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
CONDITIONS = ["full", "rag", "area", "agent"]


def main():
    defects = yaml.safe_load((HERE / "findings.yaml").read_text())["defects"]
    runs = [json.loads(x) for x in (HERE.parents[1] / "results/bug_runs.jsonl").read_text().splitlines() if x.strip()]
    seconds = collections.defaultdict(dict)
    for r in runs:
        if r["effort"] == "low":
            continue
        seconds[r["condition"].split("-")[0]][r["area"]] = r["seconds"]
    print("| Condition | Findings | Real | Harmless | Wrong | Real share | Different real bugs | Found by no other condition | Minutes per area |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---|")
    for c in CONDITIONS:
        n = collections.Counter()
        for d in defects:
            n[d["label"]] += d["found_by"].get(c, 0)
        real = [d for d in defects if d["label"] == "real" and c in d["found_by"]]
        alone = [d for d in real if len(d["found_by"]) == 1]
        total = sum(n.values())
        m = sorted(s / 60 for s in seconds[c].values())
        print(f"| {c.upper()} | {total} | {n['real']} | {n['harmless']} | {n['wrong']} | {100 * n['real'] / total:.0f}% | {len(real)} | {len(alone)} | {m[0]:.0f}–{m[-1]:.0f} |")
    labels = collections.Counter(d["label"] for d in defects)
    print(f"\n{len(defects)} different findings: {dict(labels)}")
    for area in sorted({d["package"] for d in defects}):
        row = {c: sum(1 for d in defects if d["package"] == area and d["label"] == "real" and c in d["found_by"]) for c in CONDITIONS}
        print(f"  {area}: different real bugs {row}")


if __name__ == "__main__":
    main()
