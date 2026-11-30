#!/usr/bin/env bash
set -euo pipefail
folder="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
code_root="$(cd -- "$folder/../../.." && pwd)"
exec bash "$code_root/resources/labor-b-guide/run.sh" kb "$@"
