"""Runs the unmodified dbt-adapters code behind the strongest findings. No warehouse, account or network.

  R=bench/.repos/dbt-adapters
  uv run --no-project --python 3.12 --with $R/dbt-adapters --with $R/dbt-bigquery --with $R/dbt-snowflake \
    --with $R/dbt-postgres --with $R/dbt-athena --with $R/dbt-redshift python bench/bugs/confirm_dbt.py $R

Each check prints what the code does. A check that cannot show the fault stops the script.
"""
import datetime as dt
import re
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import jinja2

ROOT = Path(sys.argv[1])
env = jinja2.Environment(extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"])


def macro(path, name, **context):
    """One macro of the repo, callable, with a small dbt-like context."""
    class Return(Exception):
        pass

    def ret(value):
        raise Return(value)

    module = env.from_string((ROOT / path).read_text()).make_module(
        {"return": ret, "modules": NS(re=re), "log": lambda *a, **k: "", **context})

    def call(*args, **kwargs):
        try:
            return getattr(module, name)(*args, **kwargs)
        except Return as value:
            return value.args[0]
    return call


def raises(kind, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except kind as e:
        return f"{type(e).__name__}: {str(e).splitlines()[0][:110]}"
    raise SystemExit("no error was raised: finding not shown")


def show(title, text):
    print(f"[{title}]\n    {text}")


# ---- BigQuery
from dbt.adapters.bigquery.connections import BigQueryConnectionManager
from dbt.adapters.bigquery.relation_configs._options import BigQueryOptionsConfig

table = NS(mview_enable_refresh=True, mview_refresh_interval=dt.timedelta(days=1), expires=None,
           description=None, labels={}, resource_tags={}, encryption_configuration=None)
minutes = BigQueryOptionsConfig.parse_bq_table(table)["refresh_interval_minutes"]
assert minutes == 0
show("bigquery refresh interval", f"a 1440 minute interval is read back as {minutes} minutes")

assert 'raw_cluster_by | join(\',\')' in (ROOT / "dbt-bigquery/src/dbt/include/bigquery/macros/materializations/table.sql").read_text()
joined = env.from_string("{{- 'customer' | join(',') -}}").render()
assert joined == "c,u,s,t,o,m,e,r"
show("bigquery cluster_by in Python models", f"cluster_by='customer' is written as {joined}")

show("bigquery upload_file schema", raises(
    AttributeError, BigQueryConnectionManager.write_file_to_table, None, None, "f.csv", "d", "s", "t", kwargs={"schema": '[{"name": "id"}]'}))

# ---- Snowflake
from dbt.adapters.snowflake.connections import SnowflakeConnectionManager, SnowflakeCredentials

creds = SnowflakeCredentials(account="a", user="u", database="d", schema="s", workload_identity_provider="AWS")
assert creds.platform_detection_timeout_seconds == 0.0
show("snowflake platform detection", "with workload_identity_provider='AWS' the timeout is still 0.0 (detection off)")

stats = NS(num_rows_inserted=5, num_rows_deleted=0, num_rows_updated=100, num_dml_duplicates=0)
response = SnowflakeConnectionManager.get_response(NS(sqlstate=None, sfqid="q", rowcount=105, stats=stats))
assert response.rows_affected == 5
show("snowflake rows_affected", f"a MERGE with 5 inserts and 100 updates reports rows_affected={response.rows_affected}")

import agate
page1, page2 = agate.Table([[1], [2]], ["x"]), agate.Table([[3]], ["x"])
show("snowflake paginated listing (finding is wrong)", f"2 + 1 rows merge to {len(page1.merge([page1, page2]).rows)}, so no page is counted twice")

# ---- Athena
from dbt.adapters.athena.connections_legacy import OperationalError
from dbt.adapters.athena.exceptions import AthenaError
from dbt.adapters.athena.impl import AthenaAdapter

A = "dbt-athena/src/dbt/include/athena/macros/"
assert not issubclass(OperationalError, AthenaError)


class Legacy:
    def _run_query(self, sql):
        raise OperationalError("TOO_MANY_OPEN_PARTITIONS: Exceeded limit of 100 open writers")


show("athena partition limit with connection_manager=pyathena",
     "fallback not reached, " + raises(OperationalError, AthenaAdapter.run_query_with_partitions_limit_catching, Legacy(), "select 1"))


class NonGlue(AthenaAdapter):
    def __init__(self):
        pass

    def _get_data_catalog(self, database):
        return {"Type": "LAMBDA", "Name": database}

    def execute_macro(self, name, kwargs=None, **_):  # athena__list_relations_without_caching is one line: this call
        return self.list_relations_without_caching(kwargs["schema_relation"])


assert "adapter.list_relations_without_caching(schema_relation)" in (ROOT / A / "adapters/metadata.sql").read_text()
show("athena listing in a non-Glue catalog", raises(RecursionError, NonGlue().list_relations_without_caching, NS(database="x", schema="s")))

show("athena null in a bucketed partition column", raises(TypeError, AthenaAdapter.murmur3_hash, NonGlue(), None, 10))

ddl = macro(A + "utils/ddl_dml_data_type.sql", "ddl_data_type")("array(timestamp)", "iceberg")
assert ddl == "timestamp"
show("athena Iceberg array type", f"array(timestamp) becomes {ddl!r} in ALTER TABLE ADD COLUMNS")

incremental = (ROOT / A / "materializations/models/incremental/incremental.sql").read_text()
test = re.search(r"and \('unique' not in s3_data_naming or external_location is not none\)", incremental).group(0)[4:]
assert not re.search(r"set\s+external_location", incremental)
hit = {n: env.from_string("{{ " + test + " }}").render(s3_data_naming=n) for n in ("schema_table", "schema_table_unique")}
assert hit == {"schema_table": "True", "schema_table_unique": "True"}
show("athena Iceberg full refresh guard", f"external_location is never set, so the test is always true: {hit}")

# ---- Redshift
from dbt.adapters.redshift.impl import RedshiftAdapter
from dbt.adapters.redshift.relation_configs.dist import RedshiftDistConfig
from dbt.adapters.redshift.relation_configs.sort import RedshiftSortConfig

user_none = NS(config=NS(credentials=NS(user=None)))
show("redshift grants with an IAM role profile (no user)", raises(AttributeError, RedshiftAdapter.standardize_grants_dict, user_none, []))

model = lambda **extra: NS(config=NS(extra=extra))  # noqa: E731
wanted = RedshiftDistConfig.from_dict(RedshiftDistConfig.parse_relation_config(model(dist="ID")))
found = RedshiftDistConfig.from_dict(RedshiftDistConfig.parse_relation_results({"diststyle": "KEY(id)"}))
assert wanted != found
show("redshift materialized view dist", f"dist='ID' -> {wanted.distkey!r}, Redshift reports {found.distkey!r}: differs on every run")

wanted = RedshiftSortConfig.from_dict(RedshiftSortConfig.parse_relation_config(model(sort="id", sort_type="interleaved")))
found = RedshiftSortConfig.from_dict(RedshiftSortConfig.parse_relation_results([{"column": "id", "sort_key_position": 1}]))
assert wanted != found and "interleaved" not in (ROOT / "dbt-redshift/src/dbt/include/redshift/macros/relations/materialized_view/create.sql").read_text()
show("redshift materialized view sort", f"wanted {wanted.sortstyle}, created and read back as {found.sortstyle}: differs on every run")

listagg = macro("dbt-redshift/src/dbt/include/redshift/macros/utils/listagg.sql", "redshift__listagg")
pattern = re.search(r",'(.*)'", str(listagg("name", "','", None, 3))).group(1)
match = re.search(pattern, "only")
assert match is None and re.search(pattern, "a,b,c,d").group(0) == "a,b,c"
one = re.search(r",'(.*)'", str(listagg("name", "','", None, 1))).group(1)
show("redshift listagg with limit_num=3", f"pattern {pattern} gives {match} for a group of one value; limit_num=1 gives the pattern {one}")

sql = []
RedshiftAdapter._set_query_group(NS(execute=sql.append), "bob's models")
show("redshift query_group", f"per model: {sql[0]}  (quote not doubled, as it is on connect)")
