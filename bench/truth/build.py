"""Write bench/questions/*.yaml. Ground truth comes from static analysis of the pinned repo plus the
hand-checked notes below. No model output is read anywhere in this file.

Usage: python bench/truth/build.py bench/.repos/dbt-adapters
"""
from __future__ import annotations

import ast
import re
import sys
import warnings
from collections import Counter, defaultdict
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from index import ADAPTERS, Repo, strip_comments  # noqa: E402

warnings.simplefilter("ignore")
r = Repo(sys.argv[1])
code = {p: strip_comments(p, t) for p, t in r.text.items()}
SRC = r"^(?!dbt-tests-adapter/).*/src/.*\.(py|sql)$"
OUT = Path(__file__).parents[1] / "questions"
MERGE = 3  # hits this close together in one file are one location
questions = []


def hits(rx, paths=SRC, text=code, flags=0):
    rx, pr = re.compile(rx, flags), re.compile(paths)
    return [(p, i) for p in sorted(text) if pr.search(p) for i, ln in enumerate(text[p].split("\n"), 1) if rx.search(ln)]


def at(suffix, pattern):
    """The one line matching `pattern` in the one file ending in `suffix`: fails loudly if the repo moved."""
    ps = [p for p in r.text if p.endswith(suffix)]
    found = [(p, i) for p in ps for i, ln in enumerate(r.text[p].split("\n"), 1) if re.search(pattern, ln)]
    assert len(found) == 1, (suffix, pattern, found)
    return found[0]


def clusters(points):
    out = []
    for p, i in sorted(set(points)):
        if out and out[-1]["path"] == p and i - out[-1]["end"] <= MERGE:
            out[-1]["end"] = i
        else:
            out.append({"path": p, "start": i, "end": i})
    return out


def add(id, type, tool, question, truth, how, optional=(), alternatives=False):
    """truth: list of points (merged into locations), or with alternatives=True a list of
    (name, [points]) where citing any one of the points counts as finding that item."""
    if alternatives:
        t = [{"what": n, "any": [{"path": p, "start": i, "end": i} for p, i in pts]} for n, pts in truth]
    else:
        t = [{"any": [c]} for c in clusters(truth)]
    questions.append({"id": id, "type": type, "tool": tool, "question": question, "derivation": how,
                      "truth": t, "optional": clusters(optional)})


comments = lambda rx, paths=SRC: hits(rx, paths, r.text)  # noqa: E731  mentions incl. comments: never penalised
NOTESTS = "Only look at files under a package's src/ directory, and ignore the dbt-tests-adapter package, tests and changelogs."

# ---------------------------------------------------------------- 1. all references
add("R1", "references", "ask",
    f"List every place where the seed configuration `quote_columns` is read from a model's config. {NOTESTS}",
    hits(r"get\(['\"]quote_columns"), "grep for get('quote_columns'", comments("quote_columns"))
flag = "enable_truthy_nulls_equals_macro"
add("R2", "references", "ask",
    f"List every place the behavior flag `{flag}` is declared, read in macros or Python, or switched on by a test. Ignore changelogs and comments.",
    hits(flag, r"\.(py|sql)$"), "grep for the flag in .py and .sql, comments removed", comments(flag, "."))
add("R3", "references", "ask",
    f"List every place where Python code reads an operating-system environment variable, including reads where the variable's name is held in a constant. {NOTESTS}",
    hits(r"getenv\(|os\.environ"), "grep for getenv and os.environ", hits(r"_ENV_VAR\b"))
add("R4", "references", "ask",
    f"List every place where the model config `on_schema_change` is read from config (not where an already-read value is passed along). {NOTESTS}",
    hits(r"get\(['\"]on_schema_change"), "grep for get('on_schema_change'", comments("on_schema_change"))
add("R5", "references", "ask",
    f"List every definition of, and every call to, the adapter method `build_catalog_relation`, from Jinja and from Python. {NOTESTS}",
    hits("build_catalog_relation"), "grep, comments removed", comments("build_catalog_relation"))
add("R6", "references", "ask",
    f"List every place where the `grants` config is read from a model, seed or snapshot config. {NOTESTS}",
    hits(r"get\(['\"]grants"), "grep for get('grants'", comments(r"grant_config"))
gate = hits(r"\buse_show_apis\(\)|redshift__use_show_apis\(\)", r"^dbt-redshift/src/.*\.(py|sql)$")
helper = [x for x in gate if x[0].endswith("metadata/helpers.sql")]
add("R7", "references", "ask",
    "In dbt-redshift, some behaviour depends on whether the SHOW APIs (datasharing) are in use. List every place under dbt-redshift/src where a decision is made on that condition, whether through the Python method or through the macro that wraps it.",
    [x for x in gate if x not in helper], "grep for the Python method and its macro wrapper; definitions are optional",
    helper + hits("use_show_apis", r"^dbt-redshift/src/", r.text) + hits("datasharing", r"^dbt-redshift/src/", r.text))
add("R8", "references", "ask",
    f"List every place where either of the model configs `merge_update_columns` or `merge_exclude_columns` is read from config (not where an already-read value is passed along). {NOTESTS}",
    hits(r"get\(['\"]merge_(update|exclude)_columns['\"]"), "grep for get('merge_update_columns' / 'merge_exclude_columns'",
    comments(r"merge_(update|exclude)_columns"))

# ---------------------------------------------------------------- 2. impact of a change
add("I1", "impact", "impact",
    "Rename the macro that builds Python scalar functions from `scalar_function_python` to `scalar_udf_python` in every adapter that implements it (for example `snowflake__scalar_function_python` becomes `snowflake__scalar_udf_python`). The SQL and JavaScript variants keep their names.",
    [at("snowflake/macros/materializations/functions/scalar.sql", r"macro snowflake__scalar_function_python"),
     at("bigquery/macros/materializations/functions/scalar.sql", r"macro bigquery__scalar_function_python"),
     at("dbt/adapters/base/relation.py", r'f"\{config.type\}_function_\{config.language\}"'),
     at("functions/test_udfs.py", r"No macro named 'scalar_function_python'")],
    "Manual: nothing calls the macro by name. The name is built in BaseRelation.get_function_macro_name and dispatched in function.sql.",
    hits(r"get_function_macro_name|_dispatch\(macro_name|_dispatch = adapter", ".") + hits("PythonUDF|python.*udf|udf.*python", "tests", r.text, re.I))
add("I2", "impact", "impact",
    "Rename the macro `get_incremental_microbatch_sql` (and its adapter-specific implementations) to `get_incremental_batched_sql`. The user-facing strategy name stays 'microbatch'.",
    hits(r"get_incremental_microbatch_sql", r"\.(py|sql)$") + [at("dbt/adapters/base/impl.py", r'macro_name = f"get_incremental_\{strategy\}_sql"')],
    "grep for the literal name, plus the f-string lookup in get_incremental_strategy_macro (manual)",
    hits(r"get_incremental_strategy_macro|raise_not_implemented\('microbatch|['\"]microbatch['\"]", "."))
add("I3", "impact", "impact",
    "Rename the built-in snapshot strategy macro `snapshot_check_strategy` to `snapshot_compare_strategy`. Users keep writing strategy='check' in their snapshot config.",
    [at("snapshots/strategies.sql", r"macro snapshot_check_strategy"), at("snapshots/strategies.sql", r"search_name = 'snapshot_' ~ name ~ '_strategy'")],
    "Manual: the only lookup is the concatenated name in strategy_dispatch",
    hits(r"strategy_dispatch|search_name", ".") + hits(r"strategy\s*[=:]\s*['\"]?check", ".", r.text))
add("I4", "impact", "impact",
    "Rename the adapter method `valid_incremental_strategies` to `supported_incremental_strategies` everywhere it is defined.",
    hits(r"\bvalid_incremental_strategies\b", r"\.(py|sql)$"), "grep, comments removed", comments("valid_incremental_strategies", "."))
add("I5", "impact", "impact",
    f"The catalog query result column `table_owner` is renamed to `relation_owner` across dbt: every adapter must now produce `relation_owner`, and code that consumes or lists catalog columns must use the new name. {NOTESTS}",
    hits(r"\btable_owner\b"), "grep for the column in SQL and Python, comments removed",
    hits(r"table_owners|COLUMN_NAMES|CATALOG_COLUMNS|to_column_dict", SRC, r.text))
add("I6", "impact", "impact",
    "Rename the property `is_dynamic_table` on SnowflakeRelation to `is_dynamic`. Include tests.",
    hits(r"\bis_dynamic_table\b", r"^dbt-snowflake/.*\.(py|sql)$"), "grep over dbt-snowflake, comments removed",
    hits(r"is_dynamic_table", "^dbt-snowflake/", r.text))
add("I7", "impact", "impact",
    f"In BaseAdapter.standardize_grants_dict, read the result columns as `principal` and `privilege` instead of `grantee` and `privilege_type`. Adapters that rely on this base implementation must return the new column names from their show-grants query; adapters with their own implementation are unaffected. {NOTESTS}",
    [at("dbt/adapters/base/impl.py", r'grantee = row\["grantee"\]'),
     at("postgres/macros/adapters.sql", r"select grantee, privilege_type"),
     at("bigquery/macros/adapters/apply_grants.sql", r"select privilege_type, grantee"),
     at("redshift/macros/adapters/apply_grants.sql", r"u\.usename as grantee")],
    "Manual: Snowflake and Spark override the method; Redshift delegates to the base only on its legacy pg_user path",
    hits(r"super\(\)\.standardize_grants_dict|def standardize_grants_dict|standardize_grants_dict\(|as privilege_type|grantee != |split\(grantee"))
quote_calls = hits(r"quote_seed_column\(", r"\.(py|sql)$")
add("I8", "impact", "impact",
    "In the adapter method `quote_seed_column(column, quote_config)`, make every parameter after `column` keyword-only, in the base class and in all overrides. List every definition to change and every call that passes those arguments positionally. Include tests.",
    [x for x in quote_calls if "def test_" not in r.text[x[0]].split("\n")[x[1] - 1]],
    "grep for definitions and calls; each call was checked to pass quote_config positionally", comments("quote_seed_column", "."))

# ---------------------------------------------------------------- 3. cross-language trace
T = "Cover Python and SQL/Jinja under src/. Leave out tests, documentation, docstrings and comments."
add("T1", "trace", "trace",
    f"the Redshift materialized view setting `auto_refresh`, from the user's model config to the DDL that is executed, including where it is compared with the live view and where it changes spelling. {T}",
    hits(r"auto_?refresh\b|AUTOREFRESH", r"^dbt-redshift/src/.*\.(py|sql)$") + hits(r"^\s+auto refresh", r"^dbt-redshift/src/.*\.sql$"),
    "grep for both spellings in dbt-redshift/src, comments removed", hits(r"auto_?refresh", "^dbt-redshift/", r.text, re.I))
add("T2", "trace", "trace",
    f"the Snowflake dynamic table config `immutable_where`, from model config through Python relation config and change detection to the DDL. {T}",
    hits(r"immutable_where", r"^dbt-snowflake/src/.*\.(py|sql)$"), "grep in dbt-snowflake/src, comments removed",
    hits(r"immutable.?where", "^dbt-snowflake/", r.text, re.I))
add("T3", "trace", "trace",
    f"the Athena model config `lf_tags_config`, from where macros read it to the Python that applies the Lake Formation tags. {T}",
    hits(r"lf_tags_config|\badd_lf_tags\b", r"^dbt-athena/src/.*\.(py|sql)$"), "grep in dbt-athena/src, comments removed",
    hits(r"lf_tags|LfTags", "^dbt-athena/", r.text))
add("T4", "trace", "trace",
    f"`query_tag` in dbt-snowflake: the profile setting and the model config, and every place it is set on, reset on or removed from a session. {T}",
    hits(r"query_tag", r"^dbt-snowflake/src/.*\.(py|sql)$"), "grep in dbt-snowflake/src, comments removed",
    hits(r"query_tag", "^dbt-snowflake/", r.text, re.I))
add("T5", "trace", "trace",
    f"the snapshot configs `hard_deletes` and legacy `invalidate_hard_deletes`, from where they are read to every place they change the generated SQL or validation. Core dbt-adapters package only. {T}",
    hits(r"hard_deletes", r"^dbt-adapters/src/.*\.(py|sql)$"), "grep in dbt-adapters/src, comments removed",
    hits(r"hard_deletes", "^dbt-adapters/", r.text))
add("T6", "trace", "trace",
    f"the Iceberg location configs `base_location_root` and `base_location_subpath`, across all adapters, from config to the location that ends up in DDL. {T}",
    hits(r"base_location_(root|subpath)"), "grep in all src, comments removed", comments(r"base_location"))

# ---------------------------------------------------------------- 4. whole-repository set questions
PRE = "(" + "|".join(ADAPTERS) + ")__(.+)$"
sql_src = "\n".join(t for p, t in code.items() if p.endswith(".sql"))
add("W1", "whole-repo", "ask",
    "Adapter classes expose Python methods to Jinja with the `@available` decorator family (`@available`, `@available.parse`, `@available.parse_none`, ...). Which of these exposed methods are never called as `adapter.<method>(...)` in any .sql file in the repository? Cite each method's definition (if several classes expose the same uncalled method, cite each).",
    [(f"{c}.{n}", [(p, l), (p, d)]) for n, p, d, l, c in r.available if not re.search(rf"\badapter\.{n}\b", sql_src)],
    "AST scan for @available methods minus adapter.<name> in all .sql files", alternatives=True)
w2 = []
for n, locs in sorted(r.dispatches.items()):
    src = [x for x in locs if re.search(SRC, x[0])]
    if src and "default__" + n not in r.macros:
        w2.append((n, src + [(p, l) for a in ADAPTERS for p, l, _ in r.macros.get(f"{a}__{n}", [])] + [(p, l) for p, l, _ in r.macros.get(n, [])]))
add("W2", "whole-repo", "ask",
    f"Which macro names are dispatched with a literal name in `adapter.dispatch('<name>', ...)` but have no `default__<name>` implementation anywhere in the repository? Cite the dispatch call for each name. {NOTESTS}",
    w2, "regex index of dispatch calls minus macros named default__*", alternatives=True)
w3 = []
for n, locs in sorted(r.macros.items()):
    m = re.match(PRE, n)
    if m and m[1] != "default" and "default__" + m[2] in r.macros:
        d = r.macros["default__" + m[2]][0][2]
        w3 += [(n, [(p, l)]) for p, l, ps in locs if len(ps) != len(d)]
add("W3", "whole-repo", "ask",
    f"Which adapter-specific macro implementations (`<adapter>__<name>`) declare a different number of parameters than the `default__<name>` implementation of the same macro? Cite each such adapter macro. {NOTESTS}",
    w3, "parsed parameter lists of every macro compared with default__", alternatives=True)
dup = defaultdict(list)
for n, locs in r.macros.items():
    if not re.match(PRE, n):
        dup[n] += [(p, l) for p, l, _ in locs if re.search(rf"macro\s+{n}\b", code[p].split("\n")[l - 1])]
add("W4", "whole-repo", "ask",
    f"Which macros without an adapter prefix are defined in more than one package of this repository, so that one definition can shadow another? Cite one definition per macro name. {NOTESTS}",
    [(n, v) for n, v in sorted(dup.items()) if len({p.split('/')[0] for p, _ in v}) > 1],
    "index of macro definitions grouped by name", alternatives=True)
everything = "\n".join(t for p, t in code.items() if p.endswith((".sql", ".py", ".yml", ".yaml")))
w5, w5opt = [], []
for n, locs in sorted(r.macros.items()):
    m = re.match(PRE, n)
    if m and m[2] not in r.dispatches and not re.match(r"(scalar|aggregate)_function_(sql|python|javascript)$", m[2]):
        if len(re.findall(rf"\b{n}\b", everything)) == len(locs):
            w5.append((n, [(p, l) for p, l, _ in locs]))
        elif not [x for x in hits(rf"\b{n}\b") if x not in [(p, l) for p, l, _ in locs]]:
            w5opt += [(p, l) for p, l, _ in locs]  # only tests use it
add("W5", "whole-repo", "ask",
    f"Find dead macros: which adapter-prefixed macros (`<adapter>__<name>`) can never run, because nothing dispatches `<name>` (by literal or by constructed name) and nothing calls the full name? Cite each definition. {NOTESTS}",
    w5, "macro index minus dispatch names minus all literal references; the <type>_function_<language> family is alive through BaseRelation.get_function_macro_name (manual)",
    w5opt, alternatives=True)
words = Counter(re.findall(r"\w+", "\n".join(t for p, t in r.text.items() if p.endswith(".py"))))
add("W6", "whole-repo", "ask",
    "dbt-tests-adapter ships reusable test classes whose names start with `Base`. Which of them are never subclassed, imported or referenced by any other Python code in the repository, so that their tests never run here? Cite each class definition.",
    [(c.name, [(p, c.lineno)]) for p, t in r.trees.items() if p.startswith("dbt-tests-adapter/src") for c in t.body
     if isinstance(c, ast.ClassDef) and c.name.startswith("Base") and words[c.name] == 1],
    "AST scan for Base* classes whose name occurs exactly once in all Python files", alternatives=True)
flags = {}
for p, i in hits(r"""name["']?\s*[=:]\s*["'][a-z_]+["']""", r"^(?!dbt-tests-adapter).*/src/.*impl\.py$"):
    ln, nxt = r.text[p].split("\n")[i - 1], r.text[p].split("\n")[i]
    if "default" in nxt:
        flags[re.search(r"""["']([a-z_]{8,})["'],?\s*$""", ln)[1]] = (p, i)
tests = "\n".join(t for p, t in r.text.items() if p.endswith(".py") and ("/tests/" in p))
assert len(flags) == 13, flags
add("W7", "whole-repo", "ask",
    "Adapters declare behavior flags (BehaviorFlag objects or equivalent dicts with a name and a default). Which declared flags are never mentioned in any Python test file in the repository? Cite each flag's declaration.",
    [(n, [(p, i), (p, i - 1)]) for n, (p, i) in flags.items() if n not in tests and n.upper() not in tests],
    "list of the 13 declared flags minus names found under any tests/ directory", alternatives=True)

if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for q in questions:
        (OUT / f"{q['id']}.yaml").write_text(yaml.safe_dump(q, sort_keys=False, width=110, allow_unicode=True))
        print(f"{q['id']:4} {q['type']:11} truth={len(q['truth']):3} optional={len(q['optional'])}")
