#!/usr/bin/env bash
set -euo pipefail
folder="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
code_root="$(cd -- "$folder/../../.." && pwd)"
python_bin="${PYTHON_BIN:-$code_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then python_bin=python3; fi
action="${1:-plan}"
if [[ $# -gt 0 ]]; then shift; fi
base=data/handoff/kb-5000-workspace
common=(--corpus "$base/data/kb/rag-vilegalexperts-200-v002/corpus"
        --index "$base/data/kb/rag-vilegalexperts-200-v002/tfidf-index-v002"
        --benchmark "$base/data/benchmarks/vilegalexperts-200-v001/prepared-v002"
        --variants vector naive-graph graph-agent1 graph-agent2 graph-agent3 legalgraphrag)
case "$action" in
  plan)
    exec "$python_bin" "$code_root/scripts/rag-benchmark.py" --workspace "$code_root" plan "${common[@]}" "$@"
    ;;
  retrieval)
    exec "$python_bin" "$code_root/scripts/rag-benchmark.py" --workspace "$code_root" run "${common[@]}" \
      --output data/runs/labor-b-six-models-retrieval-v001 "$@"
    ;;
  generate)
    exec "$python_bin" "$code_root/scripts/rag-benchmark.py" --workspace "$code_root" run "${common[@]}" \
      --mode generate --remote-model-config config/rag-benchmark-model.json \
      --credentials-file data/workers/labor-b/Others/config/xai247.credentials.local.json \
      --allow-paid-api --shared-ledger data/workers/labor-b/data/runs/kb-autonomous-v001/token-ledger.sqlite3 \
      --shared-token-limit 30000000 --pilot-token-limit 2000000 \
      --output data/runs/labor-b-six-models-generation-v001 "$@"
    ;;
  report)
    exec "$python_bin" "$code_root/scripts/rag-benchmark.py" --workspace "$code_root" report \
      --run data/runs/labor-b-six-models-retrieval-v001 "$@"
    ;;
  *) echo 'Use plan, retrieval, generate or report.' >&2; exit 2 ;;
esac
