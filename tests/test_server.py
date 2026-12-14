"""End to end over stdio: a real MCP client, the real server process, and a fake Savant HTTP endpoint."""
import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class FakeSavant(BaseHTTPRequestHandler):
    requests: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        FakeSavant.requests.append(body)
        user = body["messages"][1]["content"]
        # cite a real line by looking it up in the prompt, plus one invention
        n = re.search(r'<file path="src/db.py">.*?^(\d+)\|    return f', user, re.S | re.M)
        items = [{"group": "must-change", "path": "src/db.py", "start_line": int(n[1]), "end_line": int(n[1]),
                  "quote": "return f'select customer_id from {table}'", "note": "reads the column"},
                 {"group": "must-change", "path": "src/ghost.py", "start_line": 1, "end_line": 1, "quote": "x = 1", "note": "made up"}]
        content = json.dumps({"items": items, "answer": "One place.", "uncertain": ""})
        out = [{"choices": [{"delta": {"content": content}, "finish_reason": "stop"}]},
               {"choices": [], "usage": {"prompt_tokens": 500, "completion_tokens": 5}}]
        self.send_response(200)
        self.end_headers()
        self.wfile.write(("".join(f"data: {json.dumps(e)}\n\n" for e in out) + "data: [DONE]\n\n").encode())

    def log_message(self, *a):
        pass


@pytest.fixture
def savant_url():
    FakeSavant.requests = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeSavant)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/v1"
    srv.shutdown()


def params(repo, tmp_path, url, **env):
    keep = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "PYTHONPATH", "SYSTEMROOT")}
    return StdioServerParameters(command=sys.executable, args=["-m", "savant_oracle.server"], cwd=str(repo),
                                 env=keep | {"SUBQ_BASE_URL": url, "SUBQ_API_KEY": "test", "SAVANT_ORACLE_CACHE": str(tmp_path / "cache"), **env})


async def call(s, name, args):
    r = await s.call_tool(name, args)
    text = r.content[0].text
    return (text if r.isError else json.loads(text)), r.isError


async def test_all_five_tools(repo, tmp_path, savant_url):
    (repo / ".env").write_text("KEY=1\n")
    async with stdio_client(params(repo, tmp_path, savant_url)) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        tools = {t.name: t for t in (await s.list_tools()).tools}
        assert set(tools) == {"oracle_load", "oracle_ask", "oracle_trace", "oracle_impact", "oracle_find_bugs"}
        assert all(t.annotations.readOnlyHint for t in tools.values())
        loaded, err = await call(s, "oracle_load", {})
        assert not err and loaded["files"] == 6 and loaded["excluded"]["files"] == [".env (credential file)"]
        assert FakeSavant.requests == []  # loading sends nothing
        for name, args in [("oracle_ask", {"question": "where is customer_id read?"}), ("oracle_trace", {"entity": "customer_id"}),
                           ("oracle_impact", {"change": "rename customer_id"}), ("oracle_find_bugs", {})]:
            out, err = await call(s, name, args)
            assert not err, out
            assert [(c["path"], c["start"]) for c in out["citations"]] == [("src/db.py", 5)]
            assert out["rejected_citations"]["count"] == 1 and out["warnings"]
            assert out["coverage"]["excluded"]["by_reason"] == {"credential file": 1}
            named = name in ("oracle_ask", "oracle_trace", "oracle_impact")
            assert [p.split(": ")[0] for p in out.get("uncited_mentions", {}).get("places", [])] == (["sql/orders.sql:1"] if named else [])
        sent = [b["messages"][1]["content"] for b in FakeSavant.requests]
        prefix = os.path.commonprefix(sent)
        assert "</repository>" in prefix  # every tool shares the cached part
        assert all("KEY=1" not in t for t in sent)

        (repo / "src/db.py").write_text("# moved\n" + (repo / "src/db.py").read_text())
        out, _ = await call(s, "oracle_ask", {"question": "again"})
        assert out["coverage"]["files_changed_since_snapshot"] == 1
        assert FakeSavant.requests[-1]["messages"][1]["content"].startswith(prefix[:prefix.index("</repository>")])

        secret = "gh" + "p_" + "a1B2" * 9
        out, _ = await call(s, "oracle_impact", {"change": f"replace token {secret}"})
        assert secret not in FakeSavant.requests[-1]["messages"][1]["content"] and "masked" in out["warnings"][-1]


async def test_errors_are_readable(repo, tmp_path, savant_url):
    async with stdio_client(params(repo, tmp_path, savant_url, SUBQ_API_KEY="")) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        for args, want in [({"question": "q"}, "SUBQ_API_KEY is not set"), ({"question": "q", "snapshot_id": "nope"}, "Unknown snapshot_id"),
                           ({"question": "q", "path": os.path.expanduser("~")}, "Refusing to pack"), ({"question": "q", "path": "/nope"}, "Not a directory")]:
            out, err = await call(s, "oracle_ask", args)
            assert err and want in out, out
