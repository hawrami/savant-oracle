"""AGENT condition of the bug-finding test: Claude Code with its ordinary tools. Uses your own Claude plan.

  python bench/bugs_agent.py
"""
import json
import subprocess
import time

from agent import RULES, TOOLS
from bugs import AREAS, OUT
from common import BENCH, REPOS, read_jsonl

from savant_oracle import prompts
from savant_oracle.pack import pack
from savant_oracle.verify import as_dicts, verify

work = BENCH / ".work/agent"
files = pack(REPOS["main"]).files
done = {r["area"] for r in read_jsonl(OUT) if r["condition"] == "agent" and not r.get("error")}
for area in AREAS:
    if area in done:
        continue
    text = prompts.BUGS.format(scope=f" in {area}/src", focus="cross-file contract mismatches")
    prompt = ("Answer this about the repository in the current directory. Search as much as you need; do not edit anything.\n\n"
              f"{text}\n\n{RULES}")
    cmd = ["claude", "-p", prompt, "--model", "opus", "--setting-sources", "project", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
           "--tools", "Read,Grep,Glob,Bash", "--allowedTools", *TOOLS, "--output-format", "stream-json", "--verbose",
           "--no-session-persistence", "--json-schema", json.dumps(prompts.SCHEMA)]
    t0 = time.time()
    out = subprocess.run(cmd, cwd=work / "main", capture_output=True, text=True, timeout=3600, stdin=subprocess.DEVNULL).stdout
    (work / f"bugs-{area}.jsonl").write_text(out)
    rec = {"area": area, "condition": "agent", "effort": "default", "at": int(t0), "seconds": round(time.time() - t0, 1)}
    try:
        ev = [json.loads(x) for x in out.splitlines() if x.startswith("{")]
        res = next(e for e in reversed(ev) if e.get("type") == "result")
        body = res.get("structured_output") or json.loads(res["result"])
        uses = [c["name"] for e in ev if e.get("type") == "assistant" for c in e["message"]["content"] if c.get("type") == "tool_use"]
        good, bad = verify(body["items"], files)
        rec |= {"model": next(e.get("model") for e in ev if e.get("subtype") == "init"), "tool_calls": len([x for x in uses if x != "StructuredOutput"]),
                "completion_tokens": res["usage"]["output_tokens"], "answer": body["answer"], "uncertain": body["uncertain"],
                "citations": as_dicts(good), "rejected": bad}
    except (StopIteration, KeyError, TypeError, json.JSONDecodeError) as e:
        rec["error"] = f"{type(e).__name__}: {e}"
    with OUT.open("a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(area, "agent", rec.get("error") or f"findings={len({c['group'] for c in rec['citations']})} tools={rec['tool_calls']} {rec['seconds']}s", flush=True)
