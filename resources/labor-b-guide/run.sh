#!/usr/bin/env bash
set -euo pipefail
guide_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
code_root="$(cd -- "$guide_dir/../.." && pwd)"
python_bin="${PYTHON_BIN:-$code_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then python_bin=python3; fi
action="${1:-help}"
if [[ $# -gt 0 ]]; then shift; fi
case "$action" in
  restore-kb|restore-all)
    options=()
    if [[ "$action" == restore-all ]]; then options+=(--worker); fi
    exec "$python_bin" "$code_root/scripts/handoff-data.py" --workspace "$code_root" restore \
      --config config/labor-b-data.json --download "${options[@]}" "$@"
    ;;
  worker-configure|worker-run|worker-status|worker-stop|worker-export-results)
    worker_root="$code_root/data/workers/labor-b"
    "$python_bin" -c 'import json,sys; from pathlib import Path; a=json.loads((Path(sys.argv[1])/"assignment.json").read_text()); assert a["worker"]=="labor-b", "Wrong worker assignment"' "$worker_root"
    export PYTHON_BIN="$python_bin"
    exec bash "$worker_root/run.sh" "${action#worker-}" "$@"
    ;;
  kb)
    exec "$python_bin" "$code_root/scripts/labor-b-kb.py" --workspace "$code_root" "$@"
    ;;
  benchmark)
    exec bash "$guide_dir/benchmark-building/run.sh" "$@"
    ;;
  test)
    cd -- "$code_root"
    exec "$python_bin" -m unittest discover -s tests "$@"
    ;;
  *)
    cat <<'EOF'
LaborB handoff (run inside the office-khang checkout):
  bash resources/labor-b-guide/run.sh restore-kb       # pinned 5000-response + laws + 200/40 QA inputs
  bash resources/labor-b-guide/run.sh restore-all      # also fetch the disjoint labor-b extraction worker
  bash resources/labor-b-guide/run.sh worker-configure
  bash resources/labor-b-guide/run.sh worker-run
  bash resources/labor-b-guide/run.sh worker-status
  bash resources/labor-b-guide/run.sh worker-stop
  bash resources/labor-b-guide/run.sh kb plan
  bash resources/labor-b-guide/run.sh benchmark plan
  bash resources/labor-b-guide/run.sh benchmark retrieval
  bash resources/labor-b-guide/run.sh test
Read README.md and prompts before generation or changing the experiment protocol.
EOF
    ;;
esac
