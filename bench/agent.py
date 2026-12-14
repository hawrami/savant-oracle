"""GREP-AGENT: Claude Code alone, with its ordinary search tools, on a fixed random subset. One run per question.

  python bench/agent.py --model opus            # uses your own Claude plan
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import time
from pathlib import Path

from common import BENCH, REPOS, RESULTS, questions, read_jsonl, task_text

from savant_oracle import prompts
from savant_oracle.pack import pack
from savant_oracle.verify import as_dicts, verify

PER_TYPE = {"R": 2, "I": 3, "T": 2, "W": 3, "S": 2}
TOOLS = ["Read", "Grep", "Glob"] + [f"Bash({c} *)" for c in
         ("grep", "egrep", "rg", "find", "ls", "cat", "head", "tail", "sed -n", "wc", "sort", "uniq", "cut", "tr", "awk", "xargs grep", "comm", "diff")]
# the same answer rules the oracle gets, minus the sentences about the packed format
RULES = prompts.SYSTEM[prompts.SYSTEM.index("How to answer:"):].replace(
    "must match the numbered lines you were given", "must be real line numbers in the files, with paths relative to the working directory")


def subset() -> list[str]:
    """Stratified random sample, seeded, drawn before any agent run."""
    rng, ids = random.Random(2026), [q["id"] for q in questions()]
    return [i for t, n in PER_TYPE.items() for i in sorted(rng.sample([x for x in ids if x[0] == t], n), key=lambda x: int(x[1:]))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="opus")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    ids = subset()
    print("subset:", *ids)
    if a.list:
        return
    out = RESULTS / "runs.jsonl"
    done = {r["id"] for r in read_jsonl(out) if r["condition"] == "grep-agent" and not r.get("error")}
    packs = {k: pack(v) for k, v in REPOS.items()}
    work = BENCH / ".work/agent"
    for k, v in REPOS.items():  # a copy without git history (it would reveal the seeded edits) or project skills
        if not (work / k).exists():
            shutil.copytree(v, work / k, symlinks=True, ignore=shutil.ignore_patterns(".git", ".claude"))
    for q in questions(ids):
        if q["id"] in done:
            continue
        repo = q.get("repo", "main")
        prompt = (f"Answer this about the repository in the current directory. Search as much as you need; do not edit anything.\n\n"
                  f"{task_text(q)}\n\n{RULES}")
        cmd = ["claude", "-p", prompt, "--model", a.model, "--setting-sources", "project", "--strict-mcp-config", "--mcp-config",
               '{"mcpServers":{}}', "--tools", "Read,Grep,Glob,Bash", "--allowedTools", *TOOLS, "--output-format", "stream-json", "--verbose",
               "--no-session-persistence", "--json-schema", json.dumps(prompts.SCHEMA)]
        t0 = time.time()
        p = subprocess.run(cmd, cwd=work / repo, capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL)
        (work / f"{q['id']}.jsonl").write_text(p.stdout)
        rec = {"id": q["id"], "type": q["type"], "condition": "grep-agent", "effort": "default", "repeat": 0, "at": int(t0)}
        try:
            ev = [json.loads(x) for x in p.stdout.splitlines() if x.startswith("{")]
            res = next(e for e in reversed(ev) if e.get("type") == "result")
            body = res.get("structured_output") or json.loads(res["result"])
            uses = [c["name"] for e in ev if e.get("type") == "assistant" for c in e["message"]["content"] if c.get("type") == "tool_use"]
            u = res["usage"]
            good, bad = verify(body["items"], packs[repo].files)
            rec |= {"model": next((e.get("model") for e in ev if e.get("subtype") == "init"), a.model), "seconds": round(time.time() - t0, 1),
                    "tool_calls": len([x for x in uses if x != "StructuredOutput"]), "turns": res.get("num_turns"),
                    "prompt_tokens": u["input_tokens"] + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
                    "cached_tokens": u.get("cache_read_input_tokens", 0), "completion_tokens": u["output_tokens"],
                    "denied": len(res.get("permission_denials") or []), "answer": body["answer"], "uncertain": body["uncertain"],
                    "raw_items": len(body["items"]), "citations": as_dicts(good), "rejected": bad}
        except (StopIteration, KeyError, TypeError, json.JSONDecodeError) as e:
            rec["error"] = f"{type(e).__name__}: {e} {p.stderr[-300:]}"
        with out.open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(q["id"], rec.get("error") or f"items={rec['raw_items']} rejected={len(rec['rejected'])} tools={rec['tool_calls']} "
              f"denied={rec['denied']} {rec['seconds']}s {rec['model']}", flush=True)


if __name__ == "__main__":
    main()
