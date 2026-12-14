"""Score results/runs.jsonl against bench/questions. Writes results/scores.json and results/tables.md."""
from __future__ import annotations

import json
import random
import statistics as st
from collections import defaultdict

from common import REPOS, RESULTS, questions, read_jsonl

from savant_oracle.pack import pack
from savant_oracle.verify import Citation, uncited_mentions

TOL = 2        # lines of slack around a citation
MAX_SPAN = 40  # a citation longer than this cannot claim a location by covering half a file
LABEL = {"references": "All references", "impact": "Impact of a change", "trace": "Cross-language trace",
         "whole-repo": "Whole-repo sets", "seeded-bugs": "Planted bugs"}


def overlaps(c, s):
    return (c["path"] == s["path"] and c["end"] - c["start"] <= MAX_SPAN
            and c["start"] - TOL <= s["end"] and c["end"] + TOL >= s["start"])


def score(q, cites):
    found = [any(overlaps(c, s) for c in cites for s in t["any"]) for t in q["truth"]]
    good = opt = 0
    for c in cites:
        if any(overlaps(c, s) for t in q["truth"] for s in t["any"]):
            good += 1
        elif any(overlaps(c, s) for s in q["optional"]):
            opt += 1  # related mention, neither right nor wrong
    wrong = len(cites) - good - opt
    return {"recall": sum(found) / len(found), "found": sum(found), "truth": len(found),
            "precision": good / (good + wrong) if good + wrong else None, "wrong": wrong,
            "missed": [t.get("what") or f"{t['any'][0]['path']}:{t['any'][0]['start']}" for t, f in zip(q["truth"], found) if not f]}


def with_text_search(q, cites, files):
    """Recall when the server's plain text search for names in the question is added to the answer."""
    given = [Citation(c["path"], c["start"], c["end"], "", "", "", "") for c in cites]
    m = uncited_mentions(q.get("question") or "", files, given) or {"places": []}
    extra = [{"path": p, "start": int(n), "end": int(n)} for p, n, _ in (x.split(":", 2) for x in m["places"])]
    return score(q, cites + extra)["recall"]


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def ci(diffs, n=10000):
    """Bootstrap 95% interval over questions."""
    rng = random.Random(0)
    ms = sorted(mean([rng.choice(diffs) for _ in diffs]) for _ in range(n))
    return ms[int(n * 0.025)], ms[int(n * 0.975)]


def main():
    qs = {q["id"]: q for q in questions()}
    runs = [r for r in read_jsonl(RESULTS / "runs.jsonl") if not r.get("error")]
    files = {k: pack(REPOS[k]).files for k in {q.get("repo", "main") for q in qs.values()} if REPOS[k].is_dir()}
    key = lambda r: (r["id"], r["condition"], r["effort"], r["repeat"])  # noqa: E731
    saved = {key(r): r["recall_with_text_search"] for r in json.loads((RESULTS / "scores.json").read_text())["rows"]}
    if len(files) < len(REPOS):
        print("Some benchmark repositories are not cloned, so recall with text search is taken from results/scores.json.\n")
    rows, seen = [], set()
    for r in runs:
        if (k := (r["id"], r["condition"], r["effort"], r["repeat"])) in seen:
            continue  # a question that was accidentally asked twice: the first answer counts
        seen.add(k)
        q = qs[r["id"]]
        rows.append({**{k: r.get(k) for k in ("id", "type", "condition", "effort", "repeat", "seconds", "prompt_tokens", "cached_tokens",
                                              "completion_tokens", "raw_items", "truth_in_context", "tool_calls", "turns", "forced")},
                     "rejected": len(r["rejected"]), **score(q, r["citations"]),
                     "recall_with_text_search": with_text_search(q, r["citations"], files[repo])
                     if (repo := q.get("repo", "main")) in files else saved.get(key(r))})
        if q["type"] == "seeded-bugs":  # a finding that was not seeded may still be a real bug, so it cannot be called wrong
            rows[-1]["precision"] = rows[-1]["wrong"] = None
    by = defaultdict(list)
    for r in rows:
        by[(r["condition"], r["id"])].append(r)
    conds = [c for c in ("full", "rag", "rag500", "savant-grep", "grep-agent") if any(k[0] == c for k in by)]
    # repeats are averaged inside each question, then every question counts once
    perq = {c: {i: {"recall": mean([r["recall"] for r in by[(c, i)]]), "precision": mean([r["precision"] for r in by[(c, i)]]),
                    "recall_with_text_search": mean([r["recall_with_text_search"] for r in by[(c, i)]]),
                    "seconds": st.median(r["seconds"] for r in by[(c, i)])}
                for i in qs if (c, i) in by} for c in conds}
    pct = lambda x: "–" if x is None else f"{100 * x:.0f}%"  # noqa: E731
    avg = lambda c, ids, m: pct(mean([perq[c][i][m] for i in ids]))  # noqa: E731

    def versus(ids, a="full", b="rag", names="FULL − RAG-128K"):
        d = [perq[a][i]["recall"] - perq[b][i]["recall"] for i in ids]
        lo, hi = ci(d)
        return (f"Mean recall difference {names}: {100 * mean(d):+.1f} points (95% bootstrap interval over questions {100 * lo:+.1f} to {100 * hi:+.1f}). "
                f"Higher on {sum(x > 1e-9 for x in d)}, equal on {sum(abs(x) <= 1e-9 for x in d)}, lower on {sum(x < -1e-9 for x in d)} questions.")
    md = []
    both = [i for i in qs if all(i in perq.get(c, ()) for c in ("full", "rag"))]
    common, confirm = [i for i in both if i[0] != "C"], [i for i in both if i[0] == "C"]
    agent = perq.get("grep-agent", {})
    if common:
        md += ["### First benchmark (dbt-adapters)", "",
               "| Question type | Questions | FULL recall | RAG-128K recall | Claude Code + grep recall | FULL precision | RAG-128K precision |", "|---|---|---|---|---|---|---|"]
        for t, lab in [*LABEL.items(), (None, "**All**")]:
            ids = [i for i in common if t is None or qs[i]["type"] == t]
            g = [i for i in ids if i in agent]
            if ids:
                md.append(f"| {lab} | {len(ids)} | {avg('full', ids, 'recall')} | {avg('rag', ids, 'recall')} | "
                          + (f"{avg('grep-agent', g, 'recall')} ({len(g)} of them)" if g else "not run")
                          + f" | {avg('full', ids, 'precision')} | {avg('rag', ids, 'precision')} |")
        md += ["", versus(common)]
        rest = [i for i in common if qs[i]["type"] != "whole-repo"]
        if rest and len(rest) < len(common):
            md += ["", "Whole-repo sets only: " + versus([i for i in common if i not in rest]), "", "Everything else: " + versus(rest)]
        md += ["", f"Not part of the comparison: the server also lists exact-text matches the model missed. That search was written and adjusted after these runs. Counting its matches gives FULL {avg('full', common, 'recall_with_text_search')}, "
               f"RAG-128K {avg('rag', common, 'recall_with_text_search')} recall."]
    if ids := [i for i in common if i in agent]:
        md += ["", f"### The {len(ids)} questions Claude Code with grep also answered", "", "| Condition | Recall | Precision | Median seconds |", "|---|---|---|---|"]
        for c, lab in (("full", "FULL"), ("rag", "RAG-128K"), ("grep-agent", "Claude Code + grep")):
            md.append(f"| {lab} | {avg(c, ids, 'recall')} | {avg(c, ids, 'precision')} | {st.median(perq[c][i]['seconds'] for i in ids):.0f} |")
        use = [r for r in rows if r["condition"] == "grep-agent"]
        md += ["", f"Claude Code: median {st.median(r['tool_calls'] for r in use):.0f} tool calls and {st.median(r['prompt_tokens'] for r in use):,.0f} "
               "input tokens (summed over its turns) per question, one run each."]
    if confirm:
        md += ["", "### Confirmation set (second repository)", "", "| | Questions | FULL | RAG-128K |", "|---|---|---|---|"]
        md += [f"| {m.capitalize()} | {len(confirm)} | {avg('full', confirm, m)} | {avg('rag', confirm, m)} |" for m in ("recall", "precision")]
        md += ["", versus(confirm)]
        rest = [i for i in confirm if i != "C8"]  # its wording turned out to be ambiguous, see the README
        have = [c for c in ("full", "rag", "rag500") if all(i in perq.get(c, ()) for i in rest)]
        md += ["", "Without C8, whose wording is ambiguous: recall " + ", ".join(f"{c} {avg(c, rest, 'recall')}" for c in have) + ". " + versus(rest)]
    for lab, pre in (("first benchmark, W questions", "W"), ("confirmation set", "C")):
        if ids := [i for i in both if i[0] == pre and i in perq.get("rag500", ())]:
            md += ["", f"### A larger retrieval budget ({lab}, {len(ids)} questions)", "", "| Condition | Recall | Precision |", "|---|---|---|"]
            md += [f"| {n} | {avg(c, ids, 'recall')} | {avg(c, ids, 'precision')} |" for c, n in (("rag", "RAG-128K"), ("rag500", "RAG-500K"), ("full", "FULL"))]
            md += ["", versus(ids, b="rag500", names="FULL − RAG-500K")]
    if ids := [i for i in both if i in perq.get("savant-grep", ())]:  # reading fixed beforehand in bench/agentic/PROTOCOL.md
        md += ["", f"### Same model with search tools and a 128K window (SAVANT-GREP, {len(ids)} of the 19 whole-repository questions)", "",
               "| Questions | FULL recall | SAVANT-GREP recall | RAG-128K recall | FULL precision | SAVANT-GREP precision |", "|---|---|---|---|---|---|"]
        for lab, part in (("First repository", [i for i in ids if i[0] == "W"]), ("Second repository", [i for i in ids if i[0] == "C"]), ("**Both**", ids)):
            if part:
                md.append(f"| {lab} ({len(part)}) | {avg('full', part, 'recall')} | {avg('savant-grep', part, 'recall')} | {avg('rag', part, 'recall')} | "
                          f"{avg('full', part, 'precision')} | {avg('savant-grep', part, 'precision')} |")
        d = [perq["full"][i]["recall"] - perq["savant-grep"][i]["recall"] for i in ids]
        (lo, hi), m = ci(d), mean(d)
        clear, large = lo > 0 or hi < 0, abs(m) >= 0.15
        read = ("long context needed" if m > 0 else "grep wins") if clear and large else "parity" if not clear and not large else "unclear"
        use = [r for r in rows if r["condition"] == "savant-grep"]
        md += ["", versus(ids, b="savant-grep", names="FULL − SAVANT-GREP"), "", f"Reading by the rule written beforehand: **{read}**.", "",
               f"SAVANT-GREP per answer, median: {st.median(r['turns'] for r in use):.0f} turns, {st.median(r['tool_calls'] for r in use):.0f} tool calls, "
               f"{st.median(r['prompt_tokens'] for r in use):,.0f} input tokens over all turns, {st.median(r['seconds'] for r in use):.0f} seconds without queueing "
               f"(FULL on the same questions: {st.median(perq['full'][i]['seconds'] for i in ids):.0f}). Answers forced by a limit: {sum(bool(r['forced']) for r in use)} of {len(use)}. "
               f"Median over questions of the two-run median: {st.median(perq['savant-grep'][i]['seconds'] for i in ids):.0f} seconds."]
        late = defaultdict(list)
        for r in read_jsonl(RESULTS / "w_repeats.jsonl"):
            late[r["id"]].append(score(qs[r["id"]], r["citations"])["recall"])
        if late:  # run after everything above had been scored: shown beside the result, not in it
            f = {i: mean([r["recall"] for r in by[("full", i)]] + late.get(i, [])) for i in ids}
            d = [f[i] - perq["savant-grep"][i]["recall"] for i in ids]
            lo, hi = ci(d)
            again = "grep wins" if hi < 0 and mean(d) <= -0.15 else "long context needed" if lo > 0 and mean(d) >= 0.15 else "unclear or parity"
            b = [f[i] - perq["rag"][i]["recall"] for i in ids]
            md += ["", f"With FULL's {sum(map(len, late.values()))} later repeats on {len(late)} questions averaged in: FULL {pct(mean(list(f.values())))}, FULL − SAVANT-GREP "
                   f"{100 * mean(d):+.1f} points ({100 * lo:+.1f} to {100 * hi:+.1f}), reading **{again}**. FULL − RAG-128K {100 * mean(b):+.1f} "
                   f"({100 * ci(b)[0]:+.1f} to {100 * ci(b)[1]:+.1f})."]
    md += ["", "### Per question", "", "| Question | Truth | " + " | ".join(f"{c} recall / prec" for c in conds) + " |", "|---|---|" + "---|" * len(conds)]
    for i, q in qs.items():
        md.append(f"| {i} {q['type']} | {len(q['truth'])} | " + " | ".join(
            f"{pct(perq[c][i]['recall'])} / {pct(perq[c][i]['precision'])}" if i in perq[c] else "" for c in conds) + " |")
    md += ["", "### Citations and latency", "", "| Condition | Runs | Citations returned | Rejected by verifier | Median s | p90 s | Median input tokens |", "|---|---|---|---|---|---|---|"]
    lat = {}
    groups = [("FULL, cold (no cached prefix)", lambda r: r["condition"] == "full" and not r["cached_tokens"]),
              ("FULL, cached prefix", lambda r: r["condition"] == "full" and r["cached_tokens"]),
              ("RAG-128K", lambda r: r["condition"] == "rag")] + [
                  ("RAG-500K", lambda r: r["condition"] == "rag500"), ("SAVANT-GREP", lambda r: r["condition"] == "savant-grep"), ("Claude Code + grep", lambda r: r["condition"] == "grep-agent")]
    for name, f in groups:
        g = [r for r in rows if f(r)]
        if g:
            s = sorted(r["seconds"] for r in g)
            tot, rej = sum(r["raw_items"] for r in g), sum(r["rejected"] for r in g)
            lat[name] = {"n": len(g), "median": st.median(s), "p90": s[min(len(s) - 1, int(0.9 * len(s)))]}
            md.append(f"| {name} | {len(g)} | {tot} | {rej} ({100 * rej / max(tot, 1):.1f}%) | {st.median(s):.0f} | {lat[name]['p90']:.0f} | "
                      f"{int(st.median(r['prompt_tokens'] or 0 for r in g)):,} |")
    (RESULTS / "tables.md").write_text("\n".join(md) + "\n")
    (RESULTS / "scores.json").write_text(json.dumps({"per_question": perq, "latency": lat, "rows": rows}, indent=1))
    print("\n".join(md))


if __name__ == "__main__":
    main()
