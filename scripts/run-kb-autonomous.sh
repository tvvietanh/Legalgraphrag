#!/usr/bin/env bash
set -euo pipefail
code_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
common_git="$(git -C "$code_root" rev-parse --path-format=absolute --git-common-dir)"
workspace="${VNLEGAL_WORKSPACE:-$(dirname -- "$common_git")}"
python_bin="$workspace/.venv/bin/python"
if [[ ! -x "$python_bin" ]]; then python_bin=python3; fi
action="${1:-check}"
case "$action" in
  start|schedule)
    "$python_bin" "$code_root/scripts/kb-supervisor.py" check --workspace "$workspace"
    mkdir -p "$workspace/data/runs/kb-autonomous-v001"
    nohup "$python_bin" -u "$code_root/scripts/kb-supervisor.py" "$action" --workspace "$workspace" \
      >> "$workspace/data/runs/kb-autonomous-v001/supervisor.log" 2>&1 < /dev/null &
    echo "Đã gửi yêu cầu. Dùng: bash scripts/run-kb-autonomous.sh status"
    ;;
  check|status|stop|clean)
    "$python_bin" "$code_root/scripts/kb-supervisor.py" "$action" --workspace "$workspace"
    ;;
  *) echo 'Dùng: run-kb-autonomous.sh [check|start|schedule|status|stop|clean]';exit 2;;
esac
