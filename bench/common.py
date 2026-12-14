from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import yaml

BENCH = Path(__file__).parent
ROOT = BENCH.parent
sys.path.insert(0, str(ROOT))
RESULTS = ROOT / "results"
REPOS = {"main": BENCH / ".repos/dbt-adapters", "seeded": BENCH / ".work/seeded/dbt-adapters", "confirm": BENCH / ".repos/confirm"}

from savant_oracle import prompts  # noqa: E402


def questions(ids: list[str] | None = None) -> list[dict]:
    qs = [yaml.safe_load(p.read_text()) for p in sorted((BENCH / "questions").glob("*.yaml"))]
    order = "RITWSC"
    qs.sort(key=lambda q: (order.index(q["id"][0]), int(q["id"][1:])))
    return [q for q in qs if not ids or q["id"] in ids or q["id"][0] in ids]


def task_text(q: dict) -> str:
    """Exactly the prompt the matching MCP tool sends."""
    if q["tool"] == "bugs":
        return prompts.BUGS.format(scope=q["scope"], focus=q["focus"])
    return {"ask": prompts.ASK.format(question=q.get("question")), "trace": prompts.TRACE.format(entity=q.get("question")),
            "impact": prompts.IMPACT.format(change=q.get("question"))}[q["tool"]]


def load_key() -> None:
    """Developer convenience: SUBQ_API_KEY, or the file named by SUBQ_API_KEY_FILE."""
    if not os.environ.get("SUBQ_API_KEY") and os.environ.get("SUBQ_API_KEY_FILE"):
        os.environ["SUBQ_API_KEY"] = Path(os.environ["SUBQ_API_KEY_FILE"]).expanduser().read_text().strip()


def read_jsonl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []
