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
run_dir="$workspace/data/runs/kb-extraction-500-v001"
if [[ ! -x "$python_bin" ]]; then
  echo 'Không tìm thấy Python trong .venv của workspace.' >&2
  exit 1
fi
case "${1:-status}" in
  start)
    [[ -d "$run_dir" ]] || { echo 'Chưa có input đã chuẩn bị.' >&2; exit 1; }
    [[ ! -e "$run_dir/stop-requested.json" ]] || { echo 'Còn yêu cầu dừng; cần kiểm tra trước khi chạy tiếp.' >&2; exit 1; }
    if [[ "${2:-}" == '--foreground' ]]; then
      "$python_bin" -u "$code_root/scripts/run-extraction-500.py" --workspace "$workspace" --run --through 500 --stream 2>&1 | tee -a "$run_dir/worker.log"
      exit 0
    fi
    nohup "$python_bin" -u "$code_root/scripts/run-extraction-500.py" --workspace "$workspace" --run --through 500 --stream >> "$run_dir/worker.log" 2>&1 < /dev/null &
    printf '%s\n' "$!" > "$run_dir/worker.pid"
    echo 'Đã gửi lệnh chạy nền. Dùng status để xác nhận runner_active và xem worker.log.' ;;
  stop)
    [[ -d "$run_dir" ]] || { echo 'Chưa có thư mục run.' >&2; exit 1; }
    if [[ ! -e "$run_dir/stop-requested.json" ]]; then
      printf '%s\n' '{"reason":"operator_stop_after_current_request"}' > "$run_dir/stop-requested.json"
    fi
    echo 'Đã yêu cầu dừng sau request hiện tại; không hủy request đang có thể tính phí.' ;;
  status) exec "$python_bin" "$code_root/scripts/run-extraction-500.py" --workspace "$workspace" --status ;;
  health) exec "$python_bin" "$code_root/scripts/run-extraction-500.py" --workspace "$workspace" --health-check ;;
  diagnose) exec "$python_bin" "$code_root/scripts/check-api-network.py" --workspace "$workspace" --network ;;
  plan-resume) exec "$python_bin" "$code_root/scripts/run-extraction-500.py" --workspace "$workspace" --plan-resume ;;
  report) exec "$python_bin" "$code_root/scripts/report-extraction-500.py" --workspace "$workspace" ;;
  resume-first) exec "$python_bin" "$code_root/scripts/run-extraction-500.py" --workspace "$workspace" --run --through 5 --stream --resume-skip-uncertain ;;
  prepare) exec "$python_bin" "$code_root/scripts/prepare-extraction-500.py" --workspace "$workspace" ;;
  first) exec "$python_bin" "$code_root/scripts/run-extraction-500.py" --workspace "$workspace" --run --through 5 --stream ;;
  continue) exec "$python_bin" "$code_root/scripts/run-extraction-500.py" --workspace "$workspace" --run --through 500 --stream ;;
  *) echo 'Sử dụng: bash scripts/run-extraction-500.sh [status|report|health|diagnose|plan-resume|prepare|first|resume-first|continue|start [--foreground]|stop]' >&2; exit 2 ;;
esac
