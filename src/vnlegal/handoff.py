"""Frozen response inputs and checksum-pinned, credential-free handoffs."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import zipfile

from .rag.storage import file_digest, inside, read_json, write_json, write_rows


def _copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if file_digest(source) != file_digest(target):
            raise ValueError('Conflicting snapshot input')
        return
    shutil.copyfile(source, target)


def prepare_snapshot(workspace, output, count=5000):
    workspace, output = Path(workspace).resolve(), Path(output).resolve()
    if output.exists() or not output.is_relative_to(workspace) or count < 1:
        raise ValueError('Use a new repository-local snapshot directory')
    selected, seen = [], set()
    for path in sorted((workspace / 'data/runs').glob('request-corpus-v001-job-*/summary.json')):
        summary = read_json(path)
        if summary.get('status') == 'running' or summary.get('in_flight_or_interrupted', 0):
            continue
        for row in summary.get('rows', []):
            if (row.get('response_received') and row.get('artifact_dir') and row.get('request_id')
                    and row.get('case_id') not in seen):
                selected.append((path, row))
                seen.add(row['case_id'])
                if len(selected) == count:
                    break
        if len(selected) == count:
            break
    if len(selected) != count:
        raise ValueError(f'Only {len(selected)} frozen complete-response cases; requested {count}')
    output.mkdir(parents=True)
    dest = output / 'workspace'
    dest.mkdir()
    grouped, statuses, sources = defaultdict(list), Counter(), {}
    accepted_names = ('raw-content.txt', 'raw-response.sse', 'raw-response.json', 'output.json', 'validation.json')
    for summary_path, original in selected:
        row = dict(original)
        cid = row['case_id']
        run = summary_path.parent
        folder = inside(workspace, row['artifact_dir'])
        target = inside(dest, row['artifact_dir'])
        for name in accepted_names:
            if (folder / name).exists():
                _copy(folder / name, target / name)
        if not (target / 'raw-content.txt').exists():
            raise ValueError('A selected response has no saved model content')
        original_mapping = run / 'input-cohort/inputs' / cid.replace(':', '-') / 'source-map.json'
        mapping = read_json(original_mapping)
        source = mapping['source']
        raw = inside(workspace, source['uri'])
        if file_digest(raw) != source['sha256']:
            raise ValueError('Stale selected response source')
        new_uri = 'data/handoff-sources/' + source['sha256'] + '.txt'
        _copy(raw, dest / new_uri)
        mapping['original_source_uri'] = source['uri']
        mapping['source'] = dict(source, uri=new_uri)
        target_mapping = dest / original_mapping.relative_to(workspace)
        write_json(target_mapping, mapping, exclusive=True)
        for name in ('request.json', 'output.schema.json', 'segments.jsonl', 'excluded-segments.jsonl'):
            p = original_mapping.parent / name
            if p.exists():
                _copy(p, target_mapping.parent / name)
        # Keep the extraction result and technical classification, omit transport/header details.
        public_row = {k: row[k] for k in ('case_id', 'request_id', 'status', 'response_received',
            'artifact_dir', 'seconds', 'usage', 'flags', 'finished_at') if k in row}
        write_json(target / 'metadata.json', public_row, exclusive=True)
        grouped[str(run.relative_to(workspace))].append(public_row)
        statuses[row['status']] += 1
        sources[cid] = dict(source_uri=new_uri, source_sha256=source['sha256'],
                            original_run=str(run.relative_to(workspace)), status=row['status'])
    for rel, rows in grouped.items():
        write_json(dest / rel / 'summary.json', dict(status='frozen_response_snapshot', rows=rows,
            responses_received=len(rows), note='Read-only subset for KB construction; NOT a resumable extraction job.'), exclusive=True)
    # Include law inputs and the already frozen 200/40 QA pilot, never API credentials.
    for rel in ('data/normalized/task-07-compact-v002/laws',
                'data/benchmarks/vilegalexperts-200-v001/prepared-v002',
                'data/kb/rag-vilegalexperts-200-v002/corpus',
                'data/kb/rag-vilegalexperts-200-v002/tfidf-index-v002'):
        source = inside(workspace, rel)
        if not source.is_dir():
            raise ValueError('Missing pinned handoff law/benchmark input: ' + rel)
        for p in sorted(source.rglob('*')):
            if p.is_file():
                _copy(p, dest / p.relative_to(workspace))
    write_json(dest / 'data/handoff/selected-cases.json', sources, exclusive=True)
    write_json(dest / 'data/handoff/matter-groups.pending.json', {cid: None for cid in sources}, exclusive=True)
    write_json(dest / 'data/handoff/run-list.json', sorted(grouped), exclusive=True)
    files = {}
    for p in sorted(dest.rglob('*')):
        if p.is_file():
            rel = str(p.relative_to(dest))
            if 'credentials' in p.name or p.suffix in ('.sqlite3', '.env'):
                raise ValueError('Credential/accounting file forbidden in shared KB snapshot')
            files[rel] = dict(sha256=file_digest(p), bytes=p.stat().st_size)
    manifest = dict(schema_version='vnlegal.kb-input-snapshot.v1', cases=count, statuses=dict(statuses),
        unique_case_ids=count, source_runs=sorted(grouped), files=files,
        created_at=datetime.now(timezone.utc).isoformat(), production_ready=False,
        selection='First unique complete responses in sorted frozen corpus jobs; not a representative random sample',
        technical_pass_is_legal_review=False, grouping_status='pending: null groups must be resolved before case graph evaluation')
    write_json(output / 'snapshot-manifest.json', manifest, exclusive=True)
    write_json(dest / 'snapshot-manifest.json', manifest, exclusive=True)
    archive_path = output / 'kb-inputs-5000.tar.gz'
    with tarfile.open(archive_path, 'w:gz', compresslevel=3, dereference=True) as archive:
        for path in sorted(dest.rglob('*')):
            if path.is_file():
                archive.add(path, arcname=str(path.relative_to(dest)), recursive=False)
    receipt = dict(cases=count, statuses=dict(statuses), archive=archive_path.name,
                   bytes=archive_path.stat().st_size, sha256=file_digest(archive_path),
                   manifest_sha256=file_digest(output / 'snapshot-manifest.json'), production_ready=False)
    write_json(output / 'snapshot-receipt.json', receipt, exclusive=True)
    return receipt


def safe_restore(archive_path, destination, *, max_bytes=30 * 1024**3):
    """Validate the entire tar namespace, then install without overwriting edits."""
    from .datasets import install
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    count = 0
    with tarfile.open(archive_path, 'r:gz') as archive:
        members = archive.getmembers()
        names = {}
        total = 0
        for m in members:
            name = m.name.rstrip('/')
            if (not name or name in names or Path(name).is_absolute() or '..' in Path(name).parts
                    or '\\' in name or not (m.isdir() or m.isfile() or m.islnk())):
                raise ValueError('Unsafe or duplicate archive member')
            inside(destination, name)
            if m.islnk():
                link = m.linkname
                if link not in names or not names[link].isfile():
                    raise ValueError('Hardlink must refer to a prior regular archive file')
                inside(destination, link)
            names[name] = m
            total += names[m.linkname].size if m.islnk() else m.size
            if total > max_bytes or len(names) > 500000:
                raise ValueError('Archive exceeds restore limit')
        for m in members:
            if m.isdir():
                continue
            target = inside(destination, m.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            staged_path = None
            try:
                with archive.extractfile(m) as source, tempfile.NamedTemporaryFile(
                        dir=target.parent, delete=False) as staged:
                    staged_path = Path(staged.name)
                    shutil.copyfileobj(source, staged)
                    staged.flush()
                install(staged_path, target)
            finally:
                if staged_path is not None:
                    staged_path.unlink(missing_ok=True)
            count += 1
    manifest_path = destination / 'snapshot-manifest.json'
    if manifest_path.exists():
        for rel, expected in read_json(manifest_path)['files'].items():
            p = inside(destination, rel)
            if p.stat().st_size != expected['bytes'] or file_digest(p) != expected['sha256']:
                raise ValueError('Restored KB snapshot checksum mismatch')
    return count


def configure_hf(root):
    """Use only project-local auth/cache, with application-scoped verified IPv4 HTTPS."""
    os.environ['HF_HOME'] = str(Path(root).resolve() / '.hf')
    os.environ.setdefault('HF_HUB_DISABLE_UPDATE_CHECK', '1')
    os.environ.setdefault('HF_HUB_DISABLE_XET', '1')  # Keep downloads on the verified IPv4 HTTPX transport.
    import httpx
    from huggingface_hub import set_client_factory
    set_client_factory(lambda: httpx.Client(transport=httpx.HTTPTransport(local_address='0.0.0.0', verify=True),
        follow_redirects=True, timeout=httpx.Timeout(120, connect=10)))


def restore_handoff(root, config, *, worker=False, download=False):
    root = Path(root).resolve()
    release = read_json(config)
    names = ['snapshot'] + (['worker'] if worker else [])
    if not download:
        return dict(api_called=False, download=False, repo=release['repo_id'], revision=release['revision'],
                    artifacts={n: release['artifacts'][n] for n in names})
    configure_hf(root)
    from huggingface_hub import hf_hub_download
    results = {}
    for name in names:
        entry = release['artifacts'][name]
        downloaded = Path(hf_hub_download(release['repo_id'], entry['path'], repo_type='dataset',
                                        revision=release['revision']))
        if downloaded.stat().st_size != entry['bytes'] or file_digest(downloaded) != entry['sha256']:
            raise ValueError('Pinned HF archive checksum mismatch')
        destination = inside(root, entry['destination'])
        results[name] = dict(files=safe_restore(downloaded, destination), destination=str(destination.relative_to(root)))
    return dict(download=True, repo=release['repo_id'], revision=release['revision'], results=results)


def build_guide_zip(code, output):
    """Bundle the complete code tree and guide; never traverse data/auth/venvs/Git."""
    code, output = Path(code).resolve(), Path(output).resolve()
    if output.exists():
        raise FileExistsError('Choose a new guide zip output')
    allowed_dirs = {'src', 'scripts', 'tests', 'schemas', 'config', 'prompts', 'docs', 'skills', 'resources'}
    allowed_files = {'README.md', 'AGENTS.md', 'conventions.md', 'pyproject.toml', '.gitignore'}
    files = []
    for current, dirs, names in os.walk(code):
        rel_dir = Path(current).relative_to(code)
        dirs[:] = [d for d in dirs if d not in ('__pycache__', '.git', '.hf', '.venv', '.pytest_cache')
                   and (rel_dir.parts or d in allowed_dirs)]
        for name in names:
            rel = rel_dir / name
            if not rel_dir.parts and name not in allowed_files:
                continue
            if name.endswith(('.pyc', '.credentials.local.json', '.zip')) or name.startswith('.env'):
                continue
            p = code / rel
            if p.is_symlink():
                raise ValueError('Symlink forbidden in code handoff')
            files.append((rel.as_posix(), p))
    required = {'src/vnlegal/handoff.py', 'scripts/handoff-data.py', 'config/labor-b-data.json',
                'resources/labor-b-guide/README.md', 'resources/labor-b-guide/run.sh', 'pyproject.toml'}
    if not required <= {rel for rel, _ in files}:
        raise ValueError('Incomplete handoff code/config')
    manifest = dict(schema_version='vnlegal.labor-b-code-bundle.v1', source_branch='office-khang',
        source_repository='https://github.com/tvvietanh/Legalgraphrag',
        private_data_included=False, credentials_included=False,
        files={rel: file_digest(p) for rel, p in sorted(files)})
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        def add(name, data):
            info = zipfile.ZipInfo('guide-for-laborB/' + name, date_time=(2026, 11, 30, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
        for rel, path in sorted(files):
            add('office-khang/' + rel, path.read_bytes())
        add('README.md', (code / 'resources/labor-b-guide/README.md').read_bytes())
        add('conventions.md', (code / 'resources/labor-b-guide/conventions.md').read_bytes())
        for folder in ('kb-building', 'benchmark-building', 'prompts'):
            for p in sorted((code / 'resources/labor-b-guide' / folder).glob('*.md')):
                add(folder + '/' + p.name, p.read_bytes())
        add('run-handoff.sh', b'#!/usr/bin/env bash\nset -euo pipefail\nfolder="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"\nexec bash "$folder/office-khang/resources/labor-b-guide/run.sh" "$@"\n')
        add('BUILD-MANIFEST.json', (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode())
    return dict(output=str(output), bytes=output.stat().st_size, sha256=file_digest(output), source_files=len(files))
