"""Create the seeded copy of the benchmark repo, bench/seed_bugs.patch, and questions S1-S5.

Each bug breaks a contract between two files; each edit looks plausible on its own.
Usage: python bench/truth/seed.py bench/.repos/dbt-adapters bench/.work/seeded/dbt-adapters
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import yaml

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
bench = Path(__file__).parents[1]
G = "dbt-adapters/src/dbt/include/global_project/macros/materializations/"
BUGS = [
    ("S1", "strategy_arg_dict carries the key 'predicates' but every strategy macro reads 'incremental_predicates'",
     G + "models/incremental/incremental.sql", "'incremental_predicates': incremental_predicates }", "'predicates': incremental_predicates }", 1, 1),
    ("S1", "the check snapshot strategy returns 'hard_delete' but helpers and Python read 'hard_deletes' (the timestamp strategy is right)",
     G + "snapshots/strategies.sql", '"hard_deletes": hard_deletes', '"hard_delete": hard_deletes', 2, 2),
    ("S2", "describe query aliases the column sort_key_pos but Python reads sort_key_position",
     "dbt-redshift/src/dbt/include/redshift/macros/relations/materialized_view/describe.sql", "as sort_key_position", "as sort_key_pos", 1, 1),
    ("S2", "CATALOG_COLUMNS swaps column_name and column_index relative to the column types and the row tuples built in _get_one_catalog",
     "dbt-redshift/src/dbt/adapters/redshift/impl.py", '    "column_name",\n    "column_index",\n', '    "column_index",\n    "column_name",\n', 1, 1),
    ("S3", "the dynamic table ALTER passes init warehouse before warehouse, reversed from the helper macro's signature",
     "dbt-snowflake/src/dbt/include/snowflake/macros/relations/dynamic_table/alter.sql",
     "            snowflake_warehouse,\n            snowflake_initialization_warehouse,\n            scheduler\n        ) -}}",
     "            snowflake_initialization_warehouse,\n            snowflake_warehouse,\n            scheduler\n        ) -}}", 1, 1),
    ("S3", "the parser reads snowflake_initialization_warehouse but describe_dynamic_table returns initialization_warehouse",
     "dbt-snowflake/src/dbt/adapters/snowflake/relation_configs/dynamic_table.py",
     'dynamic_table.get("initialization_warehouse")', 'dynamic_table.get("snowflake_initialization_warehouse")', 1, 1),
    ("S4", "the microbatch wrapper passes partitions and partition_by in the wrong order for bq_insert_overwrite_sql",
     "dbt-bigquery/src/dbt/include/bigquery/macros/materializations/incremental_strategy/microbatch.sql",
     "sql, unique_key, partition_by, partitions, dest_columns", "sql, unique_key, partitions, partition_by, dest_columns", 2, 2),
    ("S4", "get_table_options reads partition_expiration but the config field is partition_expiration_days",
     "dbt-bigquery/src/dbt/adapters/bigquery/impl.py", 'config.get("partition_expiration_days")', 'config.get("partition_expiration")', 0, 2),
    ("S5", "create_table_as passes 'buckets' but athena__py_save_table_as reads 'bucket_count'",
     "dbt-athena/src/dbt/include/athena/macros/materializations/models/table/create_table_as.sql",
     "'bucket_count': bucket_count", "'buckets': bucket_count", 1, 1),
    ("S5", "Python returns TOO_MANY_PARTITIONS but three macros compare with TOO_MANY_OPEN_PARTITIONS",
     "dbt-athena/src/dbt/adapters/athena/impl.py", 'return "TOO_MANY_OPEN_PARTITIONS"', 'return "TOO_MANY_PARTITIONS"', 1, 1),
]
SCOPES = {"S1": ("dbt-adapters", "the core dbt-adapters package"), "S2": ("dbt-redshift", "dbt-redshift"),
          "S3": ("dbt-snowflake", "dbt-snowflake"), "S4": ("dbt-bigquery", "dbt-bigquery"), "S5": ("dbt-athena", "dbt-athena")}

if dst.exists():
    shutil.rmtree(dst)
shutil.copytree(src, dst, symlinks=True)
truth: dict[str, list] = {}
for q, what, path, old, new, nth, expected in BUGS:  # nth: which occurrence to edit, 0 = all
    f = dst / path
    t = f.read_text()
    assert t.count(old) == expected, (path, old, t.count(old))
    points, pos, k = [], 0, 0
    while (pos := t.find(old, pos)) >= 0:
        k += 1
        if nth in (0, k):
            t = t[:pos] + new + t[pos + len(old):]
            # the first line of the edit that really differs
            skip = next(i for i, (a, b) in enumerate(zip(old + "\0", new + "\1")) if a != b)
            first = t.count("\n", 0, pos + skip) + 1
            points.append({"path": path, "start": first, "end": first + (1 if "\n" in old else 0)})
        pos += len(new)
    f.write_text(t)
    truth.setdefault(q, []).append({"what": what, "any": points})
patch = subprocess.run(["git", "-C", str(dst), "diff", "--no-color", "--no-ext-diff"], capture_output=True, check=True, text=True).stdout
(bench / "seed_bugs.patch").write_text(patch)
for q, (pkg, name) in SCOPES.items():
    d = {"id": q, "type": "seeded-bugs", "tool": "bugs", "repo": "seeded",
         "scope": f" in {name} (files under {pkg}/src)",
         "focus": "cross-file contract mismatches, where one file produces or passes something (a key, column, argument order, "
                  "constant, config name) that another file expects differently",
         "derivation": "bugs injected by bench/truth/seed.py; see bench/seed_bugs.patch", "truth": truth[q], "optional": []}
    (bench / "questions" / f"{q}.yaml").write_text(yaml.safe_dump(d, sort_keys=False, width=110, allow_unicode=True))
    print(q, [(p["path"].split("/")[-1], p["start"]) for t in truth[q] for p in t["any"]])
