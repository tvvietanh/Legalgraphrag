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
    echo "Đang giữ supervisor ở foreground; dùng terminal khác để xem status hoặc stop."
    exec "$python_bin" -u "$code_root/scripts/kb-supervisor.py" "$action" --workspace "$workspace"
    ;;
  check|status|stop|clean)
    "$python_bin" "$code_root/scripts/kb-supervisor.py" "$action" --workspace "$workspace"
    ;;
  *) echo 'Dùng: run-kb-autonomous.sh [check|start|schedule|status|stop|clean]';exit 2;;
esac
