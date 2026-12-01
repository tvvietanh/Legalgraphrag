"""Export two disjoint portable extraction workspaces without copying credentials.

Original checkpoints/ledger remain untouched. Assigned IDs are claimed centrally
before export so another allocation cannot silently reuse the same cases.
"""
from contextlib import ExitStack
from datetime import datetime, timezone
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tarfile

from .task7_inputs import CompactRelease, file_sha
from .token_budget import TokenLedger


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    os.replace(temp, path)


def load_prep(code):
    spec = importlib.util.spec_from_file_location('distributed_prep', code / 'scripts/prepare-request-remaining.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def partition(ordered_ids, excluded, already_assigned=()):
    if len(ordered_ids) != len(set(ordered_ids)):
        raise ValueError('Duplicate corpus IDs')
    blocked = set(excluded) | set(already_assigned)
    pending = [cid for cid in ordered_ids if cid not in blocked]
    result = {'labor-a': pending[::2], 'labor-b': pending[1::2]}
    a, b = map(set, result.values())
    if a & b or a | b != set(pending) or abs(len(a) - len(b)) > 1:
        raise ValueError('Invalid disjoint partition')
    return result


def write_array(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open('x') as stream:
        stream.write('[\n')
        for row in rows:
            if count:
                stream.write(',\n')
            stream.write(json.dumps(row, ensure_ascii=False))
            count += 1
        stream.write('\n]\n')
    return {'bytes': path.stat().st_size, 'sha256': file_sha(path), 'records': count}


def _copy_code(code, output):
    for source in (code / 'src/vnlegal').rglob('*.py'):
        # RAG work is unrelated to this extraction package.
        if 'rag' in source.relative_to(code / 'src/vnlegal').parts:
            continue
        target = output / source.relative_to(code)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    for name in ('run-request-corpus.py', 'prepare-request-remaining.py',
                 'run-request-probe-1000.py', 'run-request-probe-50.py'):
        target = output / 'scripts' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(code / 'scripts' / name, target)
    target = output / 'prompts/features-context-ab.md'
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(code / 'prompts/features-context-ab.md', target)
    for name in ('worker.py', 'run.sh', 'run-live.sh', 'README.md'):
        shutil.copyfile(code / 'resources/distributed-worker' / name, output / name)
    (output / 'requirements.txt').write_text('jsonschema>=4.18,<5\n')
    (output / '.gitignore').write_text('/data/\n/Others/\n/.venv/\n*.tar.gz\n__pycache__/\n')


def build(workspace, code, output, *, assignment_id, base_url):
    workspace, code, output = Path(workspace).resolve(), Path(code).resolve(), Path(output).resolve()
    if not output.is_relative_to(workspace) or output.exists():
        raise ValueError('Use a new output folder inside repository')
    if not assignment_id or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789-' for c in assignment_id):
        raise ValueError('Invalid assignment ID')
    root = workspace / 'data/runs/request-corpus-v001'
    registry_path = workspace / 'data/distributed/assignments-v001.json'
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        for path in (root / 'driver.lock', workspace / 'data/runs/kb-extraction-500-v001/runner.lock',
                     registry_path.with_suffix('.lock')):
            lock = stack.enter_context(path.open('a'))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = read(root / 'state.json')
        if state['status'] not in ('operator_stopped', 'budget_exhausted', 'provider_budget_exhausted'):
            raise ValueError('Stop and drain the old driver first')
        if not (root / 'stop-requested.json').exists():
            raise ValueError('Keep old driver stop marker until distributed assignments are reconciled')
        for job in state.get('jobs', [])[-1:]:
            summary = workspace / job['path'] / 'summary.json'
            if summary.exists() and read(summary).get('in_flight_or_interrupted', 0):
                raise ValueError('Old requests still in flight')
        prep = load_prep(code)
        seen, baseline, narratives = prep.history(workspace, require_settled=False)
        registry = read(registry_path) if registry_path.exists() else {'schema_version': 'vnlegal.assignments.v1', 'allocations': []}
        if any(a['assignment_id'] == assignment_id for a in registry['allocations']):
            raise ValueError('Assignment already exists; keep its original folders')
        assigned = set()
        for allocation in registry['allocations']:
            if allocation['status'] != 'released_after_reconciliation':
                for worker in allocation['workers'].values():
                    p = workspace / worker['case_list']
                    if file_sha(p) != worker['case_list_sha256']:
                        raise ValueError('Prior allocation case list changed')
                    assigned.update(p.read_text().splitlines())
        ordered = (root / 'scope-case-ids.txt').read_text().splitlines()
        groups = partition(ordered, seen, assigned)
        if not any(groups.values()):
            raise ValueError('No unassigned remaining cases')
        output.mkdir(parents=True)
        workers = {}
        for name, ids in groups.items():
            package = output / name
            package.mkdir()
            _copy_code(code, package)
            case_list = package / 'data/runs/request-corpus-v001/scope-case-ids.txt'
            case_list.parent.mkdir(parents=True)
            case_list.write_text('\n'.join(ids) + '\n')
            workers[name] = dict(case_list=str(case_list.relative_to(workspace)),
                case_list_sha256=file_sha(case_list), assigned_cases=len(ids), token_limit=30000000)
        allocation = dict(assignment_id=assignment_id, status='building',
            created_at=datetime.now(timezone.utc).isoformat(), workers=workers,
            previous_accounting_preserved=True, budget_policy='NEW 60M from allocation start: 30M per worker',
            old_driver_must_remain_stopped=True)
        registry['allocations'].append(allocation)
        save(registry_path, registry)  # Claim IDs before doing lengthy I/O.
        release = CompactRelease(workspace)
        lookup = {cid: name for name, ids in groups.items() for cid in ids}
        inventories = {name: {} for name in groups}
        sources_seen = {name: {} for name in groups}
        encountered = set()
        for rel in sorted(release.manifest['files']):
            if not rel.startswith('cases/') or not rel.endswith('/cases.json'):
                continue
            shard = rel.split('/')[1]
            rows_by_worker = {name: [] for name in groups}
            for row in release.rows(rel):
                cid = row['case_id']
                if cid not in lookup:
                    continue
                if cid in encountered:
                    raise ValueError('Duplicate case in source release')
                encountered.add(cid)
                # Extraction reads facts only. Retain original raw source/span,
                # but do not duplicate decisions/reasoning into each portable table.
                rows_by_worker[lookup[cid]].append({k: row[k] for k in ('case_id', 'document_number', 'facts') if k in row})
            ref_lists = {name: [] for name in groups}
            source_ids = {name: set() for name in groups}
            for row in release.rows(f'cases/{shard}/references.json'):
                worker = lookup.get(row['subject_id'])
                if worker and row.get('field') == 'facts':
                    ref_lists[worker].append(row)
                    source_ids[worker].add(row['source_id'])
            source_lists = {name: [] for name in groups}
            for source in release.rows(f'cases/{shard}/sources.json'):
                owners = [name for name in groups if source['source_id'] in source_ids[name]]
                if not owners:
                    continue
                original = release.path(source['uri'])
                if file_sha(original) != source['sha256']:
                    raise ValueError('Source hash mismatch while exporting')
                for name in owners:
                    package = output / name
                    target = (package / source['uri']).resolve()
                    if not target.is_relative_to(package):
                        raise ValueError('Source escapes portable workspace')
                    if source['uri'] in sources_seen[name] and sources_seen[name][source['uri']] != source['sha256']:
                        raise ValueError('Conflicting source URI')
                    if not target.exists():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            os.link(original, target)
                        except OSError:
                            shutil.copyfile(original, target)
                    sources_seen[name][source['uri']] = source['sha256']
                    source_lists[name].append(source)
            for name in groups:
                if not rows_by_worker[name]:
                    continue
                for basename, rows in [('cases.json', rows_by_worker[name]), ('references.json', ref_lists[name]),
                                       ('sources.json', source_lists[name])]:
                    filename = f'cases/{shard}/{basename}'
                    target = output / name / 'data/normalized/assigned-release' / filename
                    inventories[name][filename] = write_array(target, rows)
            print(json.dumps({'phase': 'export_sources', 'shard': shard, 'cases_exported': len(encountered)}), flush=True)
        if encountered != set(lookup):
            raise ValueError('Allocated case missing from pinned source')
        parent_manifest_sha = file_sha(release.base / 'release-manifest.json')
        old_manifest = read(workspace / 'data/runs/kb-extraction-500-v001/manifest.json')
        old_limit, old_requests = prep.common.ledger_snapshot(workspace / old_manifest['ledger'])
        for name, ids in groups.items():
            package = output / name
            release_dir = package / 'data/normalized/assigned-release'
            manifest = dict(schema_version='task7-compact-v1', release_id=assignment_id + '-' + name,
                scope={'case_records': len(ids)}, files=inventories[name],
                parent_release_manifest_sha256=parent_manifest_sha, model_input_approved=False,
                purpose='portable extraction-only subset; full source bytes and facts spans retained',
                omitted_case_fields=['reasoning', 'decision_text'])
            save(release_dir / 'release-manifest.json', manifest)
            save(release_dir / 'validation.json', dict(status='passed',
                check='Disjoint source subset, original release file hashes and referenced source hashes checked',
                semantic_review=False, case_records=len(ids)))
            save(package / 'data/manifests/task7-compact-active.json', dict(release='data/normalized/assigned-release',
                manifest_sha256=file_sha(release_dir / 'release-manifest.json'),
                validation_sha256=file_sha(release_dir / 'validation.json')))
            ledger_rel = 'data/runs/kb-autonomous-v001/token-ledger.sqlite3'
            TokenLedger(package / ledger_rel, limit=30000000)
            save(package / 'data/runs/kb-extraction-500-v001/manifest.json',
                 dict(model=old_manifest['model'], ledger=ledger_rel))
            (package / 'data/runs/kb-extraction-500-v001/runner.lock').touch()
            history_dir = package / 'data/runs/imported-history'
            save(history_dir / 'summary.json', dict(status='excluded_historical_cases_only',
                rows=[dict(case_id=cid, status='historical_excluded', response_received=False) for cid in sorted(seen)],
                note='Exclusion inventory, not new responses or fresh provider usage'))
            (history_dir / 'selection.jsonl').write_text(''.join(json.dumps(dict(case_id=cid, narrative_sha256=h)) + '\n'
                for h, cid in sorted(narratives.items())))
            base = package / 'data/runs/request-corpus-v001'
            save(base / 'scope.json', dict(scope='One disjoint half of unattempted source case IDs', cases=len(ids),
                ids_sha256=file_sha(base / 'scope-case-ids.txt'),
                release_manifest_sha256=file_sha(release_dir / 'release-manifest.json'), model=old_manifest['model'],
                created_at=datetime.now(timezone.utc).isoformat(), model_api_called=False))
            save(package / 'config/worker.json', dict(worker=name, assignment_id=assignment_id,
                base_url=base_url, token_limit=30000000, wave_size=15, delay_seconds=2))
            save(package / 'config/credentials.example.json', dict(base_url=base_url, api_key=''))
            critical = {}
            for path in package.rglob('*'):
                if path.is_file():
                    relpath = str(path.relative_to(package))
                    if relpath not in sources_seen[name] and not relpath.endswith(('.sqlite3', '.lock')):
                        critical[relpath] = file_sha(path)
            assignment = dict(schema_version='vnlegal.worker-assignment.v1', assignment_id=assignment_id,
                worker=name, assigned_cases=len(ids), fresh_token_limit=30000000,
                files=critical, source_inventory=sources_seen[name],
                previous_accounted_tokens_not_reset=sum(r['charged'] for r in old_requests.values()),
                credentials_included=False, source_input_policy='Existing extraction bounds; input-blocked cases are classified locally')
            save(package / 'assignment.json', assignment)
            archive_path = output / (name + '.tar.gz')
            with tarfile.open(archive_path, 'w:gz', compresslevel=3) as archive:
                archive.add(package, arcname=name, filter=lambda info: None if
                    info.name.endswith('xai247.credentials.local.json') or '__pycache__' in info.name else info)
            workers[name].update(archive=str(archive_path.relative_to(workspace)), archive_sha256=file_sha(archive_path),
                                 archive_bytes=archive_path.stat().st_size, assignment_sha256=file_sha(package / 'assignment.json'))
            print(json.dumps({'phase': 'package_ready', 'worker': name, **workers[name]}), flush=True)
        allocation['status'] = 'assigned'
        allocation['old_ledger_tokens_at_split'] = sum(r['charged'] for r in old_requests.values())
        save(registry_path, registry)
        receipt = dict(allocation, excluded_historical_cases=len(seen),
            old_token_limit=old_limit, total_new_budget=60000000,
            total_new_assigned_cases=sum(len(ids) for ids in groups.values()),
            overlap_cases=0, old_checkpoint_untouched=True, credentials_in_archives=False)
        save(output / 'split-receipt.json', receipt)
        return receipt


def import_results(workspace, archive_path, assignment_path, output):
    """Read-only extraction of result data: reject links, traversal and credentials."""
    workspace, output = Path(workspace).resolve(), Path(output).resolve()
    if output.exists() or not output.is_relative_to(workspace):
        raise ValueError('Choose a new import folder inside repository')
    assignment_path = Path(assignment_path)
    expected = read(assignment_path)
    with tarfile.open(archive_path, 'r:gz') as archive:
        members = archive.getmembers()
        names = set()
        for m in members:
            if m.name in names or not (m.isdir() or m.isfile()) or Path(m.name).is_absolute() or '..' in Path(m.name).parts:
                raise ValueError('Unsafe or duplicate archive member')
            names.add(m.name)
            if m.name != 'assignment.json' and not m.name.startswith('data/runs/') and m.name not in ('data', 'data/runs'):
                raise ValueError('Only assignment and run artifacts may be imported')
        received = json.loads(archive.extractfile('assignment.json').read())
        if received != expected:
            raise ValueError('Results belong to a different assignment')
        needed = sum(m.size for m in members if m.isfile())
        if needed + 100 * 1024 * 1024 > shutil.disk_usage(workspace).free:
            raise ValueError('Insufficient disk space for import')
        output.mkdir(parents=True)
        for m in members:
            target = output / m.name
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('xb') as stream, archive.extractfile(m) as source:
                    shutil.copyfileobj(source, stream)
    scope_path = assignment_path.parent / 'data/runs/request-corpus-v001/scope-case-ids.txt'
    allowed = set(scope_path.read_text().splitlines())
    rows = []
    for p in sorted((output / 'data/runs').glob('request-corpus-v001-job-*/summary.json')):
        for row in read(p).get('rows', []):
            if row['case_id'] not in allowed:
                raise ValueError('Result contains an unassigned case')
            copy = dict(row)
            if copy.get('artifact_dir'):
                artifact = (output / copy['artifact_dir']).resolve()
                if not artifact.is_relative_to(output):
                    raise ValueError('Result artifact escapes import folder')
                copy['artifact_dir'] = str(artifact.relative_to(workspace))
            rows.append(copy)
    name = 'distributed-import-' + expected['assignment_id'] + '-' + expected['worker']
    summary = workspace / 'data/runs' / name / 'summary.json'
    if summary.exists():
        raise ValueError('Assignment already imported; preserve prior import')
    save(summary, dict(status='imported', rows=rows, assignment_id=expected['assignment_id'],
                       worker=expected['worker'], archive_sha256=file_sha(archive_path)))
    return dict(imported_rows=len(rows), responses_received=sum(bool(r.get('response_received')) for r in rows),
                worker=expected['worker'], summary=str(summary.relative_to(workspace)))
