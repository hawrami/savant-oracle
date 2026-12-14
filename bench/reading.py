"""How much text reaches the caller: one oracle result against everything a search agent reads. Writes results/reading.json.

FULL: the tool result is rebuilt from the saved answer with the server's own code, including coverage, usage and uncited mentions.
SAVANT-GREP: characters of tool output in the transcripts under bench/.work/savant_grep (not in the repository; their totals are kept here).
Tokens are estimated at the 3.2 characters per token that the packer uses for code."""
from __future__ import annotations

import json
import re
import statistics as st
from types import SimpleNamespace

from common import BENCH, REPOS, RESULTS, questions, read_jsonl

from savant_oracle import server
from savant_oracle.pack import CHARS_PER_TOKEN, pack
from savant_oracle.verify import Citation, uncited_mentions


def result_chars(r: dict, q: dict, packed) -> int:
    cites = [Citation(**c) for c in r["citations"]]
    snap = SimpleNamespace(id="0" * 12, root="/path/to/repository")
    view = SimpleNamespace(files=packed.files, excluded=packed.excluded, changed=[], deleted=[])
    use = SimpleNamespace(prompt_tokens=r["prompt_tokens"], cached_tokens=r["cached_tokens"], completion_tokens=r["completion_tokens"],
                          seconds=r["seconds"], queued_seconds=r["queued"] or 0, finish_reason=r["finish"])
    out = server._result(snap, view, {"answer": r["answer"], "uncertain": r["uncertain"]}, cites, r["rejected"], use, 0)
    if missed := uncited_mentions(q.get("question") or "", packed.files, cites):
        out["uncited_mentions"] = missed
    return len(json.dumps(out, indent=2, ensure_ascii=False))


def main() -> None:
    qs = {q["id"]: q for q in questions() if q["id"][0] in "WC"}
    packs = {k: pack(REPOS[k]) for k in {q.get("repo", "main") for q in qs.values()}}
    runs = [r for r in read_jsonl(RESULTS / "runs.jsonl") if r["id"] in qs and not r.get("error")]
    full = {r["id"]: result_chars(r, qs[r["id"]], packs[qs[r["id"]].get("repo", "main")]) for r in runs if r["condition"] == "full"}
    grep = {}
    for p in sorted((BENCH / ".work/savant_grep").glob("[WC]*.jsonl")):
        i, rep = re.match(r"([WC]\d+)_(\d+)_", p.name).groups()
        calls = [x for x in read_jsonl(p) if "tool" in x]
        assert len(calls) == next(r["tool_calls"] for r in runs if (r["condition"], r["id"], r["repeat"]) == ("savant-grep", i, int(rep))), p.name
        grep[f"{i}/{rep}"] = sum(x["chars"] for x in calls)
    if not grep:
        raise SystemExit("No transcripts in bench/.work/savant_grep: run bench/savant_grep.py first. results/reading.json was left unchanged.")
    tok = lambda xs: round(st.median(xs.values()) / CHARS_PER_TOKEN)  # noqa: E731
    res = {"chars_per_token": CHARS_PER_TOKEN, "median_tokens": {"oracle_result": tok(full), "search_agent_tool_output": tok(grep)},
           "oracle_result_chars": full, "search_agent_tool_output_chars": grep}
    (RESULTS / "reading.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res["median_tokens"]), len(full), "oracle results,", len(grep), "search runs")


if __name__ == "__main__":
    main()
