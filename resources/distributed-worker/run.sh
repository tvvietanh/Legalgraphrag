#!/usr/bin/env bash
set -euo pipefail
worker_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python_bin="${PYTHON_BIN:-$worker_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then python_bin=python3; fi
exec "$python_bin" "$worker_root/worker.py" "$@"
