#!/usr/bin/env bash
set -euo pipefail
worker_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ $# -eq 0 ]]; then set -- run; fi
exec bash "$worker_root/run.sh" "$@"
