"""Prepare a frozen candidate snapshot or restore pinned laborB handoff inputs."""
import argparse
import json
from pathlib import Path
import sys

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / 'src'))
from vnlegal.handoff import prepare_snapshot, restore_handoff
from vnlegal.rag.storage import inside


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace', type=Path, default=Path.cwd())
    sub = p.add_subparsers(dest='action', required=True)
    a = sub.add_parser('prepare-snapshot')
    a.add_argument('--output', required=True)
    a.add_argument('--count', type=int, default=5000)
    b = sub.add_parser('restore')
    b.add_argument('--config', default='config/labor-b-data.json')
    b.add_argument('--worker', action='store_true')
    b.add_argument('--download', action='store_true')
    args = p.parse_args()
    root = args.workspace.resolve()
    result = prepare_snapshot(root, inside(root, args.output), args.count) if args.action == 'prepare-snapshot' else restore_handoff(
        root, inside(root, args.config), worker=args.worker, download=args.download)
    print(json.dumps(result, ensure_ascii=False, indent=2))
