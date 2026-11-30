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
case "$mode" in
  prepare) exec "$python_bin" -u "$code_root/scripts/prepare-request-remaining.py" --workspace "$workspace" "$@" ;;
  plan) exec "$python_bin" "$code_root/scripts/run-request-remaining.py" --workspace "$workspace" "$@" ;;
  run) exec "$python_bin" -u "$code_root/scripts/run-request-remaining.py" --workspace "$workspace" --run "$@" ;;
  status) exec "$python_bin" "$code_root/scripts/run-request-remaining.py" --workspace "$workspace" --status "$@" ;;
  *) echo 'Sử dụng: bash scripts/run-request-remaining.sh [prepare --case-list PATH|plan|run|status] [Python options]' >&2; exit 2 ;;
esac
