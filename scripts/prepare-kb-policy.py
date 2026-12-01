"""Prepare scoped grouping and warning policy without model calls or data edits."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.kb_preparation import prepare

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--workspace',type=Path,required=True)
p.add_argument('--snapshot',type=Path,required=True)
p.add_argument('--selection',type=Path,required=True)
p.add_argument('--final-checks',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
a=p.parse_args();root=a.workspace.resolve()
def local(path):
    result=(root/path).resolve()
    if not result.is_relative_to(root):p.error('Paths must remain inside workspace')
    return result
print(json.dumps(prepare(local(a.snapshot),local(a.selection),local(a.final_checks),local(a.output)),ensure_ascii=False,indent=2))
