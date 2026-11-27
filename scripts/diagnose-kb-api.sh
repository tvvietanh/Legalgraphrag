#!/usr/bin/env bash
set -euo pipefail
code_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
common_git="$(git -C "$code_root" rev-parse --path-format=absolute --git-common-dir)"
workspace="${VNLEGAL_WORKSPACE:-$(dirname -- "$common_git")}"
python_bin="$workspace/.venv/bin/python"
if [[ ! -x "$python_bin" ]]; then python_bin=python3; fi
"$python_bin" - "$code_root" "$workspace" <<'PY'
import json
from pathlib import Path
import sys
code,workspace=map(Path,sys.argv[1:])
sys.path.insert(0,str(code/'src'))
from vnlegal.agents.remote_model import configured_credentials,list_remote_models,RemoteModelError
try:
    with configured_credentials(workspace,{},'Others/config/xai247.credentials.local.json'):
        result=list_remote_models({})
    print(json.dumps({'status':result['status'],'model_count':result['model_count'],
        'gpt_6_1_sol_available':'gpt-6.1-sol' in result['models'],'generation_called':False}))
except RemoteModelError as exc:
    print(json.dumps({'status':'blocked','diagnostic':str(exc),'generation_called':False}))
    raise SystemExit(2)
except Exception as exc:
    print(json.dumps({'status':'blocked','error_type':type(exc).__name__,'generation_called':False}))
    raise SystemExit(2)
PY
