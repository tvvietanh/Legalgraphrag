"""Freeze recorded extraction passes and prepare offline human review.

No model, credential, ledger or network access. Human approval stays pending.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import csv
import json
import platform
import random
import shutil

from .extraction_batch import quality


ARTIFACTS = {'output': 'output.json', 'original_validation': 'validation.json',
             'metadata': 'metadata.json', 'raw_content': 'raw-content.txt',
             'raw_response': 'raw-response.sse', 'raw_response_json': 'raw-response.json'}


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def rows(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def write_rows(path, values):
    with Path(path).open('x') as stream:
        for value in values:
            stream.write(json.dumps(value, ensure_ascii=False) + '\n')


def inside(root, relative):
    p = (root / relative).resolve()
    if not p.is_relative_to(root.resolve()):
        raise ValueError('Path escapes permitted root')
    return p


class Store:
    def __init__(self, root):
        self.root, self.files, self.cached = root, {}, {}

    def put(self, source):
        source = Path(source)
        # Only call this on settled artifacts or read-once captured input files.
        if str(source) in self.cached:
            return self.cached[str(source)]
        return self.put_bytes(source.read_bytes(), source.suffix, str(source))

    def put_bytes(self, data, suffix='', origin=None):
        digest = sha256(data).hexdigest()
        rel = f'objects/{digest[:2]}/{digest}{suffix}'
        path = self.root / rel
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as stream:
                stream.write(data)
        ref = dict(path=rel, sha256=digest, bytes=len(data))
        self.files[rel] = ref
        if origin is not None:
            self.cached[origin] = ref
        return ref


def workspace_for(root, record):
    # Derive workspace from the recorded summary, rather than a hardcoded release.
    summary = inside(root, record['summary'])
    workspace = summary.parent.parent.parent.parent
    if not workspace.is_relative_to(root):
        raise ValueError('Invalid recorded summary location')
    return workspace, summary.parent


def freeze(root, inventory, output):
    root, inventory, output = Path(root).resolve(), Path(inventory).resolve(), Path(output).resolve()
    if not output.is_relative_to(root) or not inventory.is_relative_to(root):
        raise ValueError('Keep input inventory and output inside repository')
    if output.exists():
        raise FileExistsError('Use a new snapshot path; never overwrite a snapshot')
    selected = rows(inventory)
    if len({x['case_id'] for x in selected}) != len(selected):
        raise ValueError('Duplicate selected case ID')
    if shutil.disk_usage(root).free < 4_000_000_000:
        raise ValueError('At least 4GB free space required for this snapshot')
    output.mkdir(parents=True)
    store = Store(output)
    inventory_ref = store.put(inventory)
    summaries, selections, records = {}, {}, []
    for item in selected:
        cid = item['case_id']
        origin = item['preferred_record']
        workspace, run = workspace_for(root, origin)
        summary_path = inside(root, origin['summary'])
        if summary_path not in summaries:
            data = summary_path.read_bytes()
            summaries[summary_path] = (json.loads(data), store.put_bytes(data, '.json', str(summary_path)))
        summary, summary_ref = summaries[summary_path]
        matches = [r for r in summary.get('rows', [])
                   if r.get('case_id') == cid and r.get('status') == 'technical_pass']
        row = next((r for r in matches if r.get('request_id') == origin.get('request_id')), matches[0] if matches else None)
        record = dict(case_id=cid, origin=origin, original_row=row, refs={}, issues=[],
                      legacy_layout=False, human_review_status='pending', selection=None,
                      summary_ref=summary_ref, historical_pass_records=item.get('records', []))
        if row is None:
            record['issues'].append('recorded_pass_no_longer_found')
        folder = inside(root, origin['artifact_dir']) if origin.get('artifact_dir') else run / 'responses' / cid.replace(':', '-')
        record['legacy_layout'] = not bool(origin.get('artifact_dir'))
        for role, filename in ARTIFACTS.items():
            path = folder / filename
            if path.is_file():
                record['refs'][role] = store.put(path)
        for role in ('output', 'original_validation', 'metadata', 'raw_content'):
            if role not in record['refs']:
                record['issues'].append('missing_' + role)
        candidates = [run / 'input-cohort/selection.jsonl', run / 'selection.jsonl',
                      workspace / 'data/runs/kb-extraction-500-v001/selection.jsonl']
        entry = None
        for path in candidates:
            if not path.exists():
                continue
            if path not in selections:
                data = path.read_bytes()
                selections[path] = ({r['case_id']: r for r in (json.loads(line) for line in data.decode().splitlines())},
                                    store.put_bytes(data, '.jsonl', str(path)))
            lookup, selection_ref = selections[path]
            if cid in lookup:
                entry = lookup[cid]
                record['selection_ref'] = selection_ref
                break
        if entry is None:
            record['issues'].append('missing_selection_entry')
        else:
            record['selection'] = entry
            for role, relative in [('request', entry['request']),
                                   ('source_map', str(Path(entry['request']).parent / 'source-map.json')),
                                   ('source_text', entry['source']['uri'])]:
                path = inside(workspace, relative)
                if path.is_file():
                    record['refs'][role] = store.put(path)
                else:
                    record['issues'].append('missing_' + role)
        records.append(record)
        if len(records) % 500 == 0:
            print(json.dumps({'event': 'snapshot_progress', 'cases_frozen': len(records)}), flush=True)
    write_rows(output / 'cases.jsonl', records)
    write_rows(output / 'files.jsonl', sorted(store.files.values(), key=lambda x: x['path']))
    validator_files = {}
    for name in ('extraction_batch.py', 'context_experiment.py', 'segmented_evidence.py', 'pass_snapshot.py'):
        source = Path(__file__).parent / name
        dest = output / 'validator-code' / name
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(source, dest)
        validator_files[str(dest.relative_to(output))] = sha256(dest.read_bytes()).hexdigest()
    manifest = dict(schema_version='vnlegal.pass-snapshot.v1', created_at=datetime.now(timezone.utc).isoformat(),
                    selected_cases=len(records), selection_basis='Fixed previously approved technical_pass inventory',
                    inventory_ref=inventory_ref, files=len(store.files), bytes=sum(x['bytes'] for x in store.files.values()),
                    recovered_legacy_layouts=sum(r['legacy_layout'] for r in records),
                    cases_with_missing_artifacts=sum(bool(r['issues']) for r in records),
                    cases_sha256=sha256((output / 'cases.jsonl').read_bytes()).hexdigest(),
                    files_sha256=sha256((output / 'files.jsonl').read_bytes()).hexdigest(),
                    validator_files=validator_files, python_version=platform.python_version(),
                    api_called=False, human_review_status='pending', production_ready=False,
                    scope='Stages A and B only; no matter grouping, split or KB promotion')
    write(output / 'manifest.json', manifest)
    return manifest


def validate_case(snapshot, case):
    result = dict(case_id=case['case_id'], status='technical_pass', flags=[], attention=[],
                  origin=case['origin'], human_review_status='pending', verified=False)
    if case['issues']:
        result.update(status='missing_artifacts', flags=[{'label': x} for x in case['issues']])
        return result
    refs = case['refs']
    def load(role):
        return read(inside(snapshot, refs[role]['path']))
    try:
        entry = case['selection']
        expected = [('source_text', entry['source']['sha256']), ('request', entry['request_sha256']),
                    ('source_map', entry['source_map_sha256'])]
        for role, digest in expected:
            if refs[role]['sha256'] != digest:
                result['flags'].append(dict(label='pinned_hash_mismatch', field=role))
        mapping, parsed = load('source_map'), load('output')
        source = inside(snapshot, refs['source_text']['path']).read_text()
        bundle, passage = mapping['bundle'], mapping['passage']
        if mapping.get('case_id') != case['case_id']:
            result['flags'].append(dict(label='source_map_case_mismatch'))
        if mapping['source']['sha256'] != refs['source_text']['sha256'] or bundle['source_sha256'] != refs['source_text']['sha256']:
            result['flags'].append(dict(label='source_hash_mismatch'))
        a, b = passage['source_start'], passage['source_end']
        if not (0 <= a < b <= len(source)) or source[a:b] != passage['text']:
            result['flags'].append(dict(label='passage_source_mismatch'))
        segments = bundle['segments']
        if len({s['segment_id'] for s in segments}) != len(segments):
            result['flags'].append(dict(label='duplicate_segment_id'))
        for s in segments:
            start, end = s['start'], s['end']
            if not (a <= start < end <= b) or source[start:end] != s['text']:
                result['flags'].append(dict(label='segment_source_mismatch', segment_id=s['segment_id']))
        integrity_failed = bool(result['flags'])
        validation = quality(parsed, bundle, source, case['case_id'])
        result['validator_status'] = validation['status']
        result['flags'].extend(validation.get('flags', []))
        if integrity_failed or validation['status'] != 'technical_pass':
            result['status'] = 'validation_failed'
        elif validation.get('flags'):
            result['attention'].extend('validator_warning:' + f['label'] for f in validation['flags'])
        result.update(narrative_characters=len(passage['text']), source_characters=len(source),
                      source_sha256=refs['source_text']['sha256'],
                      stratum=entry.get('stratum', 'unknown'),
                      length_bucket='short' if len(passage['text']) < 1500 else ('medium' if len(passage['text']) < 5000 else 'long'),
                      actors=len(parsed.get('actors', [])), events=len(parsed.get('events', [])))
        if parsed.get('warnings'):
            result['attention'].append('model_declared_warnings')
        if parsed.get('unknowns'):
            result['attention'].append('model_declared_unknowns')
        if case['legacy_layout']:
            result['attention'].append('legacy_artifacts_recovered')
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, OSError) as exc:
        result.update(status='audit_error', flags=result['flags'] + [dict(label=type(exc).__name__)])
    return result


def stratified(items, count, seed):
    rng = random.Random(seed)
    groups = defaultdict(list)
    for r in sorted(items, key=lambda x: x['case_id']):
        groups[(r['origin']['workspace'], Path(r['origin']['summary']).parent.name,
                r.get('length_bucket', 'unknown'))].append(r)
    keys = sorted(groups)
    for group in groups.values():
        rng.shuffle(group)
    rng.shuffle(keys)
    selected = []
    while len(selected) < count and keys:
        for key in list(keys):
            if len(selected) == count:
                break
            selected.append(groups[key].pop())
            if not groups[key]:
                keys.remove(key)
    return selected


def audit(snapshot, seed=20261201):
    snapshot = Path(snapshot).resolve()
    if (snapshot / 'audit').exists():
        raise FileExistsError('Do not overwrite audit or human review')
    manifest = read(snapshot / 'manifest.json')
    for name in ('cases', 'files'):
        if sha256((snapshot / (name + '.jsonl')).read_bytes()).hexdigest() != manifest[name + '_sha256']:
            raise ValueError('Changed snapshot index')
    for ref in rows(snapshot / 'files.jsonl'):
        data = inside(snapshot, ref['path']).read_bytes()
        if sha256(data).hexdigest() != ref['sha256'] or len(data) != ref['bytes']:
            raise ValueError('Changed frozen object')
    for rel, expected in manifest['validator_files'].items():
        if (sha256((snapshot / rel).read_bytes()).hexdigest() != expected or
                sha256((Path(__file__).parent / Path(rel).name).read_bytes()).hexdigest() != expected):
            raise ValueError('Validator differs from pinned snapshot code')
    cases = rows(snapshot / 'cases.jsonl')
    results = []
    for case in cases:
        results.append(validate_case(snapshot, case))
        if len(results) % 500 == 0:
            print(json.dumps({'event': 'revalidation_progress', 'cases_checked': len(results)}), flush=True)
    dest = snapshot / 'audit'
    dest.mkdir()
    write_rows(dest / 'results.jsonl', results)
    passed = [r for r in results if r['status'] == 'technical_pass']
    failed = [r for r in results if r['status'] != 'technical_pass']
    focus = stratified(failed, min(30, len(failed)), seed)
    selected_ids = {r['case_id'] for r in focus}
    attention = [r for r in passed if r['attention'] and r['case_id'] not in selected_ids]
    focus += stratified(attention, 30 - len(focus), seed + 1)
    selected_ids = {r['case_id'] for r in focus}
    ordinary = stratified([r for r in passed if r['case_id'] not in selected_ids], 100 - len(focus), seed + 2)
    sample = [(r, 'attention_or_failure') for r in focus] + [(r, 'revalidated_pass') for r in ordinary]
    if len(sample) < min(100, len(results)):
        selected_ids = {r['case_id'] for r, _ in sample}
        sample += [(r, 'additional_failure') for r in stratified([r for r in failed if r['case_id'] not in selected_ids],
                                                               100-len(sample), seed+3)]
    sample.sort(key=lambda x: x[0]['case_id'])
    write_rows(dest / 'review-sample.jsonl', [dict(r, sample_group=group) for r, group in sample])
    (dest / 'eligible-case-ids.txt').write_text(''.join(r['case_id'] + '\n' for r in passed))
    (dest / 'quarantine-case-ids.txt').write_text(''.join(r['case_id'] + '\n' for r in failed))
    make_review(snapshot, cases, sample)
    report = dict(selected_cases=len(cases), revalidation_counts=dict(Counter(r['status'] for r in results)),
                  flag_counts=dict(Counter(f['label'] for r in results for f in r['flags'])),
                  attention_counts=dict(Counter(a for r in results for a in r['attention'])),
                  sample_cases=len(sample), sample_groups=dict(Counter(g for _, g in sample)),
                  sample_failed=sum(r['status'] != 'technical_pass' for r, _ in sample),
                  random_seed=seed, sampling='Round-robin strata: workspace, run, narrative-length bucket; up to30 failure/attention plus remaining passes',
                  human_review_status='pending', production_ready=False, stage_c_started=False,
                  api_called=False, legal_verification_performed=False)
    write(dest / 'report.json', report)
    return report


def fence(text):
    # Render untrusted source/model content as literal code, never HTML.
    import re
    n = max([3] + [len(m.group()) for m in re.finditer(r'`+', text)]) + 1
    return '`' * n + '\n' + text + '\n' + '`' * n + '\n'


def make_review(snapshot, cases, sample):
    dest = snapshot / 'human-review'
    dest.mkdir()
    by_case = {c['case_id']: c for c in cases}
    fields = ['number', 'case_id', 'sample_group', 'machine_status', 'form', 'reviewer', 'reviewed_at',
              'overall', 'source_integrity', 'actors', 'events', 'features', 'evidence', 'missing_information',
              'legal_interpretation', 'notes']
    csv_rows = []
    index = ['# Rà soát thủ công snapshot pass', '',
             'Tất cả phiếu đang chờ người rà soát. Không coi trạng thái máy là xác nhận nội dung pháp lý.', '',
             'Điền review.csv: đúng / sai / thiếu / chưa_xác_định; ghi người và ngày rà soát. Giữ nguyên cột ID và trạng thái máy.', '',
             'Mẫu phân tầng có tăng tỷ lệ ca cần chú ý; tỷ lệ lỗi trong mẫu không đại diện trực tiếp cho toàn bộ corpus.', '']
    for number, (result, group) in enumerate(sample, 1):
        cid = result['case_id'];case = by_case[cid];refs = case['refs']
        filename = f'{number:03d}-{cid.replace(":", "-")}.md'
        lines = [f'# Phiếu {number:03d}: {cid}', '', f'- Nhóm mẫu: {group}',
                 f'- Trạng thái kiểm tra máy: {result["status"]}',
                 '- Trạng thái người rà soát: CHƯA RÀ SOÁT',
                 '- Kiểm tra: đúng / sai / thiếu / chưa xác định; ghi bằng chứng và lý do.', '',
                 '## Lưu ý từ kiểm tra tự động', '', fence(json.dumps(dict(flags=result['flags'], attention=result['attention']),ensure_ascii=False,indent=2))]
        for role, title in [('source_text', 'Tài liệu nguồn đầy đủ'), ('source_map', 'Source map'), ('raw_response', 'Response SSE gốc')]:
            if role in refs:
                lines += [f'[{title}](../{refs[role]["path"]})', '']
        try:
            mapping = read(snapshot / refs['source_map']['path']) if 'source_map' in refs else {}
            if not isinstance(mapping, dict):mapping = {}
        except (ValueError, OSError):mapping = {}
        lines += ['## Đoạn nguồn đầu vào', '', fence(mapping.get('passage', {}).get('text', '[Thiếu đoạn nguồn]'))]
        try:parsed = read(snapshot / refs['output']['path']) if 'output' in refs else {}
        except (ValueError, OSError):
            parsed = {'unparseable_output': (snapshot / refs['output']['path']).read_text(errors='replace')}
        lines += ['## Output trích xuất', '', fence(json.dumps(parsed,ensure_ascii=False,indent=2)), '## Bằng chứng theo segment', '']
        for segment in mapping.get('bundle', {}).get('segments', []):
            lines += [f'### {segment["segment_id"]}: [{segment["start"]}, {segment["end"]})', '', fence(segment['text'])]
        lines += ['## Đánh giá của người rà soát', '',
                  '- Người rà soát / ngày:', '- Chủ thể và vai trò:', '- Sự kiện và thứ tự:',
                  '- Đặc trưng và liên kết:', '- Bằng chứng hỗ trợ đúng nội dung:',
                  '- Nội dung quan trọng bị bỏ sót:', '- Suy diễn pháp lý không có căn cứ:',
                  '- Kết luận: đúng / sai / thiếu / chưa xác định', '- Ghi chú và hướng xử lý:', '']
        (dest / filename).write_text('\n'.join(lines))
        csv_rows.append(dict(number=number, case_id=cid, sample_group=group, machine_status=result['status'], form=filename))
        index.append(f'{number}. [{cid}]({filename}) — {result["status"]}')
    with (dest / 'review.csv').open('w', newline='', encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader();writer.writerows(csv_rows)
    (dest / 'README.md').write_text('\n'.join(index) + '\n')
