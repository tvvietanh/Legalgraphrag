"""Run at most five construction cases sequentially with durable candidate review."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel, configured_credentials, strict_json
from vnlegal.datasets import inside
from vnlegal.segmented_evidence import segment_passage, wire_schema, materialize, schema_for_case
from vnlegal.token_budget import TokenLedger
from vnlegal.run_control import ControlledModel
from vnlegal.pilot_inputs import audit_inputs


def dump(path, value):
    with path.open('x') as stream: json.dump(value, stream, ensure_ascii=False, indent=2)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace', type=Path, required=True)
    p.add_argument('--cohort', required=True)
    p.add_argument('--offset', type=int, required=True)
    p.add_argument('--count', type=int, default=5)
    p.add_argument('--output', required=True)
    p.add_argument('--allow-paid-api', action='store_true')
    a = p.parse_args()
    if not a.allow_paid_api or not 1 <= a.count <= 5 or a.offset < 0:
        raise ValueError('Explicit paid approval and batch size 1..5 required')
    workspace = a.workspace.resolve(); control = workspace / 'data/runs/kb-autonomous-v001'
    approval = strict_json((control / 'authorization.json').read_bytes())
    audit_inputs(workspace, 'data/review/task-09-01-fact-input-v001', approval['pilot_manifest_sha256'])
    cohort_path = inside(workspace, a.cohort)
    statistics = strict_json((cohort_path.parent / 'statistics.json').read_bytes())
    if hashlib.sha256(cohort_path.read_bytes()).hexdigest() != statistics['cohort_sha256']:
        raise ValueError('Cohort hash mismatch')
    cases = strict_json(cohort_path.read_bytes())[a.offset:a.offset + a.count]
    if not cases: raise ValueError('Empty batch')
    output = inside(workspace, a.output); output.mkdir(parents=True, exist_ok=False)
    ledger = TokenLedger(control / 'token-ledger.sqlite3')
    report = {'status': 'running', 'offset': a.offset, 'requested_cases': len(cases),
              'cases': [], 'verified': False, 'benchmarks_run': False,
              'cohort': 'construction', 'model_id': 'gpt-6.1-sol',
              'model_revision': None, 'revision_limitation': 'provider exposes no pinned weights revision'}
    pending = []
    def save():
        report['budget'] = ledger.status()
        report['updated_at'] = datetime.now(timezone.utc).isoformat()
        (output / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        (output / 'pending.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in pending))
        checkpoint = strict_json((control / 'checkpoint.json').read_bytes())
        checkpoint.update(stage=report['status'], latest_batch=str(output.relative_to(workspace)),
                          budget=report['budget'], updated_at=report['updated_at'],
                          next_action='Inspect latest batch QC before expanding; never repeat attempted requests')
        if report['status'] == 'blocked_external':
            checkpoint['execution_authorized'] = False
        (control / 'checkpoint.json').write_text(json.dumps(checkpoint, ensure_ascii=False, indent=2))
    save()
    try:
        with configured_credentials(workspace, {}, 'Others/config/xai247.credentials.local.json'):
            for case in cases:
                source_info = case['source']
                raw = inside(workspace, source_info['uri']).read_bytes()
                if hashlib.sha256(raw).hexdigest() != source_info['sha256']:
                    raise ValueError('Source hash mismatch')
                source = raw.decode('utf-8'); cid = case['case_id']
                case_out = output / cid.replace(':', '-'); case_out.mkdir()
                result = {'case_id': cid, 'kinds': {}}; report['cases'].append(result)
                for kind in ('features', 'decision'):
                    passage = case['passages'][kind]
                    schema = strict_json((workspace / 'data/review/task-09-01-fact-input-v001' /
                                          (kind + '.output.schema.json')).read_bytes())
                    schema = schema_for_case(schema, cid)
                    dump(case_out / (kind + '.output.schema.json'), schema)
                    bundle = segment_passage(passage, source)
                    dump(case_out / (kind + '.segments.json'), bundle)
                    payload = {'case_id': cid,
                               'instructions': (ROOT / 'prompts' / ('extract-segmented-' + kind + '.md')).read_text(),
                               'segments': [{k: r[k] for k in ('segment_id', 'text')} for r in bundle['segments']],
                               'output_schema': wire_schema(schema)}
                    client = OpenAICompatibleJsonModel('gpt-6.1-sol', allow_paid_api=True,
                        max_calls=1, max_output_tokens=4096, max_input_bytes=40000,
                        timeout=180, warn_on_output_cap=True)
                    model = ControlledModel(client, ledger, control / 'responses', control)
                    result['active_kind'] = kind
                    save()
                    value = model.generate_json('construction_v001_' + cid + '_' + kind, payload)
                    dump(case_out / (kind + '.wire.json'), value)
                    canonical, checks = materialize(value, kind, schema, passage, source, bundle)
                    dump(case_out / (kind + '.response.json'), canonical)
                    result['kinds'][kind] = dict(checks, usage=client.usage,
                                                provider_metadata=client.response_metadata)
                    result.pop('active_kind', None)
                    label = 'dimension' if kind == 'features' else 'collection'
                    for ev in canonical['evidence']:
                        field = ('/features/' if kind == 'features' else '/') + ev[label] + '/' + str(ev['index'])
                        rid = hashlib.sha256((cid + ':' + field).encode()).hexdigest()[:24]
                        pending.append({'review_id': 'construction-v001-' + rid,
                            'subject_id': cid, 'field': field, 'source_id': source_info['source_id'],
                            'source_uri': source_info['uri'], 'source_sha256': source_info['sha256'],
                            'start': ev['start'], 'end': ev['end'],
                            'line_start': source.count('\n', 0, ev['start']) + 1,
                            'line_end': source.count('\n', 0, ev['end'] - 1) + 1,
                            'output': str((case_out / (kind + '.response.json')).relative_to(workspace)),
                            'status': 'candidate', 'verified': False})
                    save()
        report['status'] = 'batch_technical_passed_candidate'
    except Exception as exc:
        report.update(status='batch_halted', error_type=type(exc).__name__,
                      next_action='Inspect persisted response and ledger; no automatic API retry')
        # Print only sanitized transport errors; other exceptions may contain source text.
        from vnlegal.agents.remote_model import RemoteModelError
        if isinstance(exc, RemoteModelError):
            report.update(status='blocked_external', service_error=str(exc))
    finally: save()
    print(json.dumps({'status': report['status'], 'cases': len(report['cases']), 'budget': report['budget']}))
    return 0 if report['status'] == 'batch_technical_passed_candidate' else 2


if __name__ == '__main__': raise SystemExit(main())
