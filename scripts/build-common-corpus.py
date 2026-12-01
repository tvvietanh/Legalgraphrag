"""Prepare a priority corpus and deferred catalogs offline; preserve all originals."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.common_corpus import build

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--workspace',type=Path,required=True)
for name in ('snapshot','selection','policy','laws','output','deferred'):p.add_argument('--'+name,type=Path,required=True)
a=p.parse_args()
print(json.dumps(build(a.workspace,a.snapshot,a.selection,a.policy,a.laws,a.output,a.deferred),ensure_ascii=False,indent=2))
