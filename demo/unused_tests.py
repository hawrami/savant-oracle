#!/usr/bin/env python3
"""Check the demo answer without a model: which Base* test classes in dbt-tests-adapter does no other code name?

  python3 demo/unused_tests.py path/to/dbt-adapters
"""
import re
import sys
from collections import Counter
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
text = {p: p.read_text(errors="ignore") for p in root.rglob("*.py") if ".git" not in p.parts}
names = Counter(w for t in text.values() for w in re.findall(r"\w+", t))
found = [(p.relative_to(root), n, m[1]) for p, t in sorted(text.items()) if "dbt-tests-adapter" in p.parts
         for n, line in enumerate(t.splitlines(), 1) if (m := re.match(r"class (Base\w*)", line)) and names[m[1]] == 1]
for path, n, name in found:
    print(f"{path}:{n}  {name}")
print(f"{len(found)} classes are defined and never mentioned again")
