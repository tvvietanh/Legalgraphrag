"""Final local integrity checks and grouping/split proposals; no paid calls."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.kb_final_check import finalize

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--workspace',type=Path,required=True)
p.add_argument('--snapshot',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
p.add_argument('--benchmark',type=Path)
a=p.parse_args();root=a.workspace.resolve()
snapshot=(root/a.snapshot).resolve();output=(root/a.output).resolve()
if not snapshot.is_relative_to(root) or not output.is_relative_to(root):p.error('Paths must remain inside workspace')
print(json.dumps(finalize(snapshot,output,(root/a.benchmark).resolve() if a.benchmark else None),ensure_ascii=False,indent=2))
