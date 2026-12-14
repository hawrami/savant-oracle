#!/bin/sh
# Run inside the demo repository: does every function macro still resolve?
here=$(cd "$(dirname "$0")" && pwd)
exec uv run --quiet --no-project --python 3.12 \
  --reinstall-package dbt-adapters --reinstall-package dbt-snowflake --reinstall-package dbt-bigquery \
  --with ./dbt-adapters --with ./dbt-snowflake --with ./dbt-bigquery python "$here/check.py" "$@"
