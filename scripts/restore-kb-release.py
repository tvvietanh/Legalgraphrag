"""Restore the pinned private release without starting extraction or inference."""
import argparse
import json
from pathlib import Path
import sys
CODE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(CODE/'src'))
from vnlegal.kb_release import restore
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--workspace',type=Path,default=Path.cwd())
p.add_argument('--config',type=Path,default=CODE/'config/kb-handoff-release.json')
p.add_argument('--destination',type=Path,default=Path('.'))
p.add_argument('--download',action='store_true')
a=p.parse_args()
print(json.dumps(restore(a.workspace,a.config,a.destination,download=a.download),ensure_ascii=False,indent=2))
