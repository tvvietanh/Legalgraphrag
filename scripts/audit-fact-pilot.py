"""Audit existing Fact pilot inputs offline; output contains no source quotations."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
from vnlegal.datasets import inside
from vnlegal.pilot_inputs import audit_inputs


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace', type=Path, default=ROOT)
    p.add_argument('--review-dir', default='data/review/task-09-01-fact-input-v001')
    p.add_argument('--manifest-sha256', required=True)
    p.add_argument('--output', required=True)
    args = p.parse_args()
    target = inside(args.workspace, args.output)
    if target.exists():
        raise FileExistsError('Use a new audit output')
    result = audit_inputs(args.workspace, args.review_dir, args.manifest_sha256)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('x') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
