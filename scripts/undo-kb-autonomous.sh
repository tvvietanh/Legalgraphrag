#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
case "${1:-stop}" in
  stop) bash "$script_dir/run-kb-autonomous.sh" stop;;
  clean) bash "$script_dir/run-kb-autonomous.sh" clean;;
  *) echo 'Dùng: undo-kb-autonomous.sh [stop|clean]';exit 2;;
esac
