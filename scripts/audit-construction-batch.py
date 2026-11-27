"""Read back real batch outputs and provenance; never grant semantic approval."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from vnlegal.datasets import inside
from vnlegal.segmented_evidence import materialize, schema_for_case
from vnlegal.task7_inputs import file_sha


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace', type=Path, required=True)
    p.add_argument('--batch', required=True)
    p.add_argument('--cohort', required=True)
    a = p.parse_args(); w = a.workspace.resolve(); batch = inside(w, a.batch)
    cohort = {c['case_id']: c for c in json.loads(inside(w, a.cohort).read_bytes())}
    summary = json.loads((batch / 'summary.json').read_bytes())
    pending = [json.loads(line) for line in (batch / 'pending.jsonl').read_text().splitlines()]
    counts = Counter(); checked = []; expected_pending = []
    for case in summary['cases']:
        cid = case['case_id']; record = cohort[cid]; source = record['source']
        source_path = inside(w, source['uri'])
        if file_sha(source_path) != source['sha256']: raise ValueError('Source changed')
        text = source_path.read_bytes().decode('utf-8')
        folder = batch / cid.replace(':', '-')
        for kind in case['kinds']:
            paths = {suffix: folder / (kind + '.' + suffix + '.json')
                     for suffix in ('wire', 'response', 'segments', 'output.schema')}
            data = {suffix: json.loads(path.read_bytes()) for suffix, path in paths.items()}
            schema = schema_for_case(json.loads((w / 'data/review/task-09-01-fact-input-v001' /
                                                (kind + '.output.schema.json')).read_bytes()), cid)
            if schema != data['output.schema']: raise ValueError('Schema changed')
            canonical, checks = materialize(data['wire'], kind, schema,
                                           record['passages'][kind], text, data['segments'])
            if canonical != data['response']: raise ValueError('Canonical readback differs')
            counts[kind + '_cases'] += 1; counts[kind + '_items'] += checks['item_count']
            counts['evidence_spans'] += checks['evidence_count']
            for ev in canonical['evidence']:
                field = ('/features/' if kind == 'features' else '/') + ev.get('dimension', ev.get('collection')) + '/' + str(ev['index'])
                review_id = 'construction-v001-' + hashlib.sha256((cid + ':' + field).encode()).hexdigest()[:24]
                expected_pending.append((review_id, cid, field, source['source_id'], ev['start'], ev['end']))
            for row in case['kinds'][kind]['usage']:
                if (any(type(row.get(k)) is not int or row[k] < 0 for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')) or
                        row['total_tokens'] != row['prompt_tokens'] + row['completion_tokens']):
                    raise ValueError('Invalid usage')
                counts['reported_tokens'] += row['total_tokens']
            counts['output_cap_warnings'] += sum(not r['cap_respected'] for r in case['kinds'][kind]['provider_metadata'])
            checked.extend({'path': str(path.relative_to(w)), 'sha256': file_sha(path)} for path in paths.values())
    actual_pending = []
    for row in pending:
        if row['verified'] is not False or row['status'] != 'candidate': raise ValueError('Review status changed')
        record = cohort[row['subject_id']]; source = record['source']
        text = inside(w, source['uri']).read_bytes().decode('utf-8')
        if (row['source_sha256'] != source['sha256'] or row['source_uri'] != source['uri'] or
                row['line_start'] != text.count('\n', 0, row['start']) + 1 or
                row['line_end'] != text.count('\n', 0, row['end'] - 1) + 1):
            raise ValueError('Pending source location differs')
        actual_pending.append(tuple(row[k] for k in ('review_id', 'subject_id', 'field', 'source_id', 'start', 'end')))
    if sorted(actual_pending) != sorted(expected_pending): raise ValueError('Pending coverage mismatch')
    complete = summary['status'] == 'batch_technical_passed_candidate' and all(
        set(c['kinds']) == {'features', 'decision'} for c in summary['cases'])
    report = {'status': 'passed' if complete else 'partial', 'scope': 'technical_readback_only',
              'counts': dict(counts), 'case_count': len(summary['cases']),
              'pending_records': len(pending), 'evidence': checked,
              'semantic_verified': False, 'benchmarks_run': False}
    with (batch / 'readback-audit.json').open('x') as stream: json.dump(report, stream, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in report.items() if k != 'evidence'}))
    return 0 if complete else 2


if __name__ == '__main__': raise SystemExit(main())
