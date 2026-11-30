#!/usr/bin/env bash
set -euo pipefail
code_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "$(basename -- "$(dirname -- "$code_root")")" == '.worktrees' ]]; then
  default_workspace="$(dirname -- "$(dirname -- "$code_root")")"
else
  default_workspace="$code_root"
fi
workspace="${VNLEGAL_WORKSPACE:-$default_workspace}"
python_bin="$workspace/.venv/bin/python"
[[ -x "$python_bin" ]] || { echo 'Không tìm thấy Python .venv.' >&2; exit 1; }
mode="${1:-plan}"
if [[ $# -gt 0 ]]; then shift; fi
exec "$python_bin" -u "$code_root/scripts/run-request-corpus.py" "$mode" --workspace "$workspace" "$@"
