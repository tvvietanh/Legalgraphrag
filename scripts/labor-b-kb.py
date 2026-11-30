"""Inspect frozen KB inputs or stage reviewed case groups into candidate evidence."""
import argparse
import json
from pathlib import Path
import sys

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / 'src'))
from vnlegal.rag.storage import inside, read_json
from vnlegal.rag.extractions import prepare_extractions


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace', type=Path, default=CODE)
    p.add_argument('action', choices=['plan', 'stage'])
    p.add_argument('--snapshot', default='data/handoff/kb-5000-workspace')
    p.add_argument('--matter-groups', default='data/splits/matter-groups.reviewed.json')
    p.add_argument('--split-manifest', default='data/splits/exclusions.json')
    p.add_argument('--output', default='data/kb/labor-b-evidence-v001')
    a = p.parse_args()
    root = a.workspace.resolve()
    source = inside(root, a.snapshot)
    manifest = read_json(source / 'snapshot-manifest.json')
    if a.action == 'plan':
        result = dict(snapshot_cases=manifest['cases'], statuses=manifest['statuses'],
            production_ready=manifest['production_ready'], source_runs=manifest['source_runs'],
            matter_groups_present=inside(root, a.matter_groups).exists(),
            split_manifest_present=inside(root, a.split_manifest).exists(), api_called=False,
            next='Review grouping/split, then stage; never mark technical_pass as legally verified')
    else:
        group_path, split_path = inside(root, a.matter_groups), inside(root, a.split_manifest)
        if not group_path.exists() or not split_path.exists():
            raise SystemExit('Missing reviewed grouping/split. Read resources/labor-b-guide/kb-building/README.md')
        groups, split = read_json(group_path), read_json(split_path)
        if any(not isinstance(g, str) or not g for g in groups.values()):
            raise SystemExit('Resolve pending/null groups before staging; do not use test labels.')
        result = prepare_extractions(source, read_json(source / 'data/handoff/run-list.json'), inside(root, a.output),
            matter_groups=groups, excluded_case_ids=split.get('excluded_case_ids', []),
            excluded_group_ids=split.get('excluded_group_ids', []))
    print(json.dumps(result, ensure_ascii=False, indent=2))
