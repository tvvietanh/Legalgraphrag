"""Offline stages A/B for an explicitly approved fixed pass inventory."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from vnlegal.pass_snapshot import audit, freeze

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('action', choices=['freeze', 'audit'])
p.add_argument('--workspace', type=Path, required=True)
p.add_argument('--inventory', type=Path)
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
root = a.workspace.resolve()
output = (root / a.output).resolve()
if not output.is_relative_to(root):
    p.error('Output must remain inside workspace')
if a.action == 'freeze':
    if not a.inventory:
        p.error('--inventory is required for freeze')
    result = freeze(root, root / a.inventory, output)
else:
    result = audit(output)
print(json.dumps(result, ensure_ascii=False, indent=2))
