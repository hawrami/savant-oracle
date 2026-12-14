"""Does every function macro still resolve? Uses the repository's own name builder, no warehouse needed. Start it with check.sh.

With --renamed it also requires that JavaScript scalar functions now resolve to the new name, scalar_function_js.
"""
import re
import sys
from pathlib import Path

from dbt.adapters.base.relation import FunctionConfig
from dbt.adapters.bigquery.relation import BigQueryRelation
from dbt.adapters.snowflake.relation import SnowflakeRelation

macros = {m for f in Path(".").glob("dbt-*/src/dbt/include/**/*.sql") for m in re.findall(r"{%-?\s*macro\s+(\w+)", f.read_text())}
bad = 0
for adapter, relation in (("snowflake", SnowflakeRelation), ("bigquery", BigQueryRelation)):
    build = relation.create(database="d", schema="s", identifier="i").get_function_macro_name
    for kind, language in (("scalar", "sql"), ("scalar", "python"), ("scalar", "javascript"), ("aggregate", "javascript")):
        name = build(FunctionConfig(language=language, type=kind, runtime_version="3.12", entry_point="main"))
        found = next((m for m in (f"{adapter}__{name}", f"default__{name}") if m in macros), None)
        bad += not found
        if "--renamed" in sys.argv and (kind, language) == ("scalar", "javascript"):
            bad += found != f"{adapter}__scalar_function_js"
        print(f"{'ok    ' if found else 'BROKEN'} {adapter:9} {kind:9} {language:10} -> {found or f'no macro named {name}'}")
sys.exit(bool(bad))
