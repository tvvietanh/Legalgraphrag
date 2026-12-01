"""Build candidate layers/index offline from the pinned common corpus."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.candidate_kb import build
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--workspace',type=Path,required=True)
p.add_argument('--package',type=Path,required=True)
p.add_argument('--benchmark',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
a=p.parse_args()
print(json.dumps(build(a.workspace,a.package,a.benchmark,a.output),ensure_ascii=False,indent=2))
