#!/bin/sh
# Make a clean copy of the demo repository: ./demo/setup.sh [target directory]
set -eu
here=$(cd "$(dirname "$0")" && pwd)
dir=${1:-"$here/.work/dbt-adapters"}
sha=f312a3377d17926ddfccdd15d351fe3a990c3d5a
if [ ! -d "$dir/.git" ]; then
  mkdir -p "$dir"
  git -C "$dir" init -q
  git -C "$dir" remote add origin https://github.com/dbt-labs/dbt-adapters.git
fi
git -C "$dir" fetch -q --depth 1 origin "$sha"
git -C "$dir" checkout -q --force --detach "$sha"
git -C "$dir" clean -qfdx
echo "$dir"
