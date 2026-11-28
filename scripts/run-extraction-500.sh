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
if [[ ! -x "$python_bin" ]]; then
  echo 'Không tìm thấy Python trong .venv của workspace.' >&2
  exit 1
fi
case "${1:-status}" in
  status) exec "$python_bin" "$code_root/scripts/run-extraction-500.py" --workspace "$workspace" --status ;;
  prepare) exec "$python_bin" "$code_root/scripts/prepare-extraction-500.py" --workspace "$workspace" ;;
  first) exec "$python_bin" "$code_root/scripts/run-extraction-500.py" --workspace "$workspace" --run --through 5 ;;
  continue) exec "$python_bin" "$code_root/scripts/run-extraction-500.py" --workspace "$workspace" --run --through 500 ;;
  *) echo 'Sử dụng: bash scripts/run-extraction-500.sh [status|prepare|first|continue]' >&2; exit 2 ;;
esac
