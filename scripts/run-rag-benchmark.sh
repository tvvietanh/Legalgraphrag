#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_dir="$(cd -- "$script_dir/.." && pwd)"
if [[ "$(basename -- "$(dirname -- "$project_dir")")" == '.worktrees' ]]; then
  workspace="$(cd -- "$project_dir/../.." && pwd)"
else
  workspace="$project_dir"
fi
python_bin="$workspace/.venv/bin/python"
if [[ ! -x "$python_bin" ]]; then python_bin=python3; fi
exec "$python_bin" "$script_dir/rag-benchmark.py" --workspace "$workspace" "$@"
