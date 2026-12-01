#!/usr/bin/env bash
set -euo pipefail
worker_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python_bin="${PYTHON_BIN:-$worker_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then python_bin=python3; fi
export PYTHONUNBUFFERED=1
log_dir="$worker_root/data"
log_file="$log_dir/worker-live.log"
mkdir -p "$log_dir"
action="${1:-help}"
case "$action" in
  run)
    printf '\n[%s] RUN\n' "$(date -Is)" | tee -a "$log_file"
    set +e
    "$python_bin" "$worker_root/worker.py" "$@" 2>&1 | tee -a "$log_file"
    worker_exit=${PIPESTATUS[0]}
    set -e
    printf '[%s] Worker exit code: %s\n' "$(date -Is)" "$worker_exit" | tee -a "$log_file"
    exit "$worker_exit"
    ;;
  stop)
    printf '[%s] STOP requested\n' "$(date -Is)" | tee -a "$log_file"
    "$python_bin" "$worker_root/worker.py" "$@" 2>&1 | tee -a "$log_file"
    ;;
  status)
    "$python_bin" "$worker_root/worker.py" "$@" | tee "$log_dir/status-latest.json"
    ;;
  logs)
    touch "$log_file"
    exec tail -n 50 -F "$log_file"
    ;;
  help|-h|--help)
    printf 'Usage: bash run.sh {run|stop|status|logs}\n'
    printf 'run: foreground worker, append output/errors to %s\n' "$log_file"
    printf 'stop: finish current wave, then stop safely\n'
    printf 'status: show progress and save data/status-latest.json\n'
    printf 'logs: follow the last 50 log lines (Ctrl+C closes only tail)\n'
    ;;
  *) exec "$python_bin" "$worker_root/worker.py" "$@" ;;
esac
