"""Shows the wrong behaviour of the exploratory dbt-spark findings. No warehouse or network.

  uv run --no-project --python 3.12 --with jinja2 --with requests python bench/bugs/confirm_spark.py bench/.repos/dbt-adapters
"""
import ast
import re
import sys
from pathlib import Path

import jinja2

root = Path(sys.argv[1]) / "dbt-spark/src/dbt"
env = jinja2.Environment(extensions=["jinja2.ext.do"])
squash = lambda s: re.sub(r"\s+", " ", s).strip()  # noqa: E731

# 1. dateadd('millisecond', 1000) adds 0 seconds, and is the same SQL as 1000 microseconds
src = (root / "include/spark/macros/utils/dateadd.sql").read_text()
ctx = {"assert_not_null": lambda fn, x: f"{fn}({x})" if fn != "date" else x}
render = lambda part: squash(env.from_string(src + "{{ spark__dateadd('" + part + "', 1000, 'ts') }}").render(**ctx))  # noqa: E731
ms = render("millisecond")
assert ms == render("microsecond") and "1000 * (1/1000000) as int" in ms
print("dateadd millisecond:", ms, "-> adds", int(1000 * (1 / 1000000)), "seconds for 1000 ms")

# 2. clone.sql passes grant_config without ever setting it
clone = (root / "include/spark/macros/materializations/clone.sql").read_text()
names = [n.name for n in env.parse(re.sub(r"{%-?\s*(end)?materialization.*?%}", "", clone)).find_all(jinja2.nodes.Name) if n.name == "grant_config"]
assert names and "set grant_config" not in clone
print("clone: grant_config is read", len(names), "time(s) and set 0 times")

# 3. status() returns a dict; the failure message calls .json() on it
tree = ast.parse((root / "adapters/spark/python_submissions.py").read_text())
fn = next(k.value for n in ast.walk(tree) if isinstance(n, ast.Call) for k in n.keywords
          if k.arg == "get_state_msg_func" and "results" in ast.unparse(k.value) and "json()" in ast.unparse(k.value))
try:
    eval(compile(ast.Expression(fn), "lambda", "eval"))({"status": "Error", "results": {"data": "boom"}})
    raise SystemExit("no error: finding is wrong")
except AttributeError as e:
    print("python_submissions:", ast.unparse(fn), "->", e)

# 5. sql_header in the merge macro is undefined, so a configured header is dropped without a word
strategies = (root / "include/spark/macros/materializations/incremental/strategies.sql").read_text()
body = strategies[strategies.index("macro spark__get_merge_sql"):]
body = body[:body.index("endmacro")]
assert "sql_header if sql_header" in body and not re.search(r"set\s+sql_header", strategies)
print("merge: sql_header is used but never set; renders as", repr(env.from_string("{{ sql_header if sql_header is not none }}").render()))
