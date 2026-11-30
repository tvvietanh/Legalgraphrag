"""Build a complete credential-free laborB code/guide zip; data is pinned on HF."""
import argparse
import json
from pathlib import Path
import sys

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / 'src'))
from vnlegal.handoff import build_guide_zip

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, default=CODE)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    print(json.dumps(build_guide_zip(a.source, a.output), indent=2))
