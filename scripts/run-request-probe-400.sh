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
sample_args=(--output-dir data/runs/request-probe-400-v001
  --seed-probe data/runs/request-probe-50-v001
  --target-cases 400 --max-accounted-tokens 2500000)
case "$mode" in
  plan) exec "$python_bin" "$code_root/scripts/run-request-probe-50.py" --workspace "$workspace" "${sample_args[@]}" "$@" ;;
  run) exec "$python_bin" -u "$code_root/scripts/run-request-probe-50.py" --workspace "$workspace" --run "${sample_args[@]}" "$@" ;;
  status) exec "$python_bin" "$code_root/scripts/run-request-probe-50.py" --workspace "$workspace" --status "${sample_args[@]}" "$@" ;;
  *) echo 'Sử dụng: bash scripts/run-request-probe-400.sh [plan|run|status] [Python options]' >&2; exit 2 ;;
esac
