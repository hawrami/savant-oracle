"""The demo rename, done by a small model with and without the plugin. 4 runs per arm: a demonstration, not a statistic.

Fixed before the first run: the prompt, the model, the tools, the starting commit and the pass check below.
Both arms get the same prompt, which does not mention the plugin. The plugin is the only difference.

  python demo/trial.py          # uses your own Claude plan and SUBQ_API_KEY
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(os.environ.get("TRIAL_DIR") or Path(tempfile.gettempdir()) / "savant-oracle-trial")  # outside this repository
OUT = ROOT / "results/haiku_trial.jsonl"
MODEL, RUNS, TIMEOUT = "haiku", 4, 2400
COMMIT = "f312a3377d17926ddfccdd15d351fe3a990c3d5a"  # checked out fresh for every run by setup.sh
PROMPT = ("Rename the dbt macro `scalar_function_javascript` to `scalar_function_js` in every adapter. Users keep configuring the language as "
          "`javascript`, and JavaScript functions must still build. Before editing, find everything that depends on this macro, with whatever "
          "tools you have. Then make the edits. Do not commit.")
TOOLS = ["Read", "Edit", "Write", "Grep", "Glob"] + [f"Bash({c} *)" for c in
         ("grep", "rg", "git diff", "git status", "git log", "git grep", "cat", "sed", "find", "ls", "head", "tail", "cd", "echo", "wc")]
BUILT_IN = "Read,Edit,Write,Grep,Glob,Bash,Skill,ToolSearch"  # no subagents, web or messaging, in either arm
PLUGIN_TOOLS = "mcp__plugin_savant-oracle_savant-oracle__*"
CHECK = ["sh", str(ROOT / "demo/check.sh"), "--renamed"]  # pass = exit code 0


def command(arm: str, model: str = MODEL) -> list[str]:
    cmd = ["claude", "-p", PROMPT, "--model", model, "--setting-sources", "project", "--permission-mode", "acceptEdits",
           "--output-format", "stream-json", "--verbose", "--no-session-persistence",
           "--tools", BUILT_IN, "--allowedTools", *TOOLS]
    return cmd + ([PLUGIN_TOOLS, "--plugin-dir", str(ROOT)] if arm == "with" else [])


ENV = os.environ | {"ENABLE_CLAUDEAI_MCP_SERVERS": "false"}  # keep personal connectors out of both arms


def run(arm: str, n: int) -> dict:
    repo = WORK / f"{arm}-{n}"
    subprocess.run([os.environ.get("DEMO_SETUP", str(ROOT / "demo/setup.sh")), str(repo)], check=True, capture_output=True)
    t0 = time.time()
    try:
        out = subprocess.run(command(arm), cwd=repo, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL, env=ENV).stdout
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode()
    seconds = round(time.time() - t0)
    (WORK / f"{arm}-{n}.jsonl").write_text(out)
    ev = [json.loads(x) for x in out.splitlines() if x.startswith("{")]
    uses = [c for e in ev if e.get("type") == "assistant" for c in e["message"]["content"] if c.get("type") == "tool_use"]
    end = next((e for e in ev if e.get("type") == "result"), {})
    check = subprocess.run(CHECK, cwd=repo, capture_output=True, text=True)
    waited = 0.0  # time the oracle spent queueing for the shared rate limit
    for e in ev:
        for c in e["message"]["content"] if e.get("type") == "user" and isinstance(e["message"]["content"], list) else []:
            text = c.get("content") if isinstance(c, dict) else ""
            text = text if isinstance(text, str) else "".join(x.get("text", "") for x in text or [])
            if '"waited_for_rate_limit_seconds"' in text:
                waited += float(text.split('"waited_for_rate_limit_seconds":')[1].split("}")[0].split(",")[0])
    diff = subprocess.run(["git", "diff", "--stat"], cwd=repo, capture_output=True, text=True).stdout
    return {"arm": arm, "run": n, "passed": check.returncode == 0, "seconds": seconds, "rate_limit_wait_seconds": round(waited),
            "tool_calls": len(uses), "oracle_calls": [u["name"].split("__")[-1] for u in uses if "savant-oracle" in u["name"]],
            "denied": len(end.get("permission_denials") or []), "ended": end.get("subtype", "timeout"),
            "model": next((e.get("model") for e in ev if e.get("subtype") == "init"), MODEL), "check": check.stdout.splitlines(),
            "check_error": check.stderr[-300:] if not check.stdout else "", "files_changed": diff.splitlines(), "final": (end.get("result") or "")[:1500],
            "protocol": hashlib.sha256(Path(__file__).read_bytes() + (ROOT / "demo/check.py").read_bytes()).hexdigest()[:12]}


def main():
    arms = sys.argv[1:] or ["without", "with"]
    WORK.mkdir(parents=True, exist_ok=True)
    done = {(r["arm"], r["run"]) for r in map(json.loads, OUT.read_text().splitlines())} if OUT.exists() else set()
    for n in range(1, RUNS + 1):
        for arm in arms:
            if (arm, n) in done:
                continue
            r = run(arm, n)
            with OUT.open("a") as f:
                f.write(json.dumps(r) + "\n")
            print(arm, n, "PASS" if r["passed"] else "FAIL", f"{r['seconds']}s", f"{r['tool_calls']} tool calls", r["oracle_calls"], r["ended"], flush=True)


if __name__ == "__main__":
    main()
