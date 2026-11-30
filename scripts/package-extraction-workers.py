"""Create portable disjoint extraction packages, or safely import worker results."""
import argparse
import json
from pathlib import Path
import sys

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / 'src'))
from vnlegal.distributed_extraction import build, import_results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace', type=Path, required=True)
    sub = p.add_subparsers(dest='action', required=True)
    b = sub.add_parser('build')
    b.add_argument('--output', required=True)
    b.add_argument('--assignment-id', required=True)
    b.add_argument('--base-url', help='Defaults to existing explicitly used local credential URL; key is never copied')
    i = sub.add_parser('import-results')
    i.add_argument('--archive', required=True)
    i.add_argument('--assignment', required=True)
    i.add_argument('--output', required=True)
    a = p.parse_args()
    root = a.workspace.resolve()
    def inside(value):
        path = (root / value).resolve()
        if not path.is_relative_to(root):
            raise ValueError('Path outside repository')
        return path
    if a.action == 'build':
        base = a.base_url
        if base is None:
            base = json.loads((root / 'Others/config/xai247.credentials.local.json').read_text())['base_url']
        result = build(root, CODE, inside(a.output), assignment_id=a.assignment_id, base_url=base)
    else:
        result = import_results(root, inside(a.archive), inside(a.assignment), inside(a.output))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    raise SystemExit(main())
