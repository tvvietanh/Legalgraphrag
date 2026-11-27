"""Audit extraction inputs without calling models or approving legal content."""
import json
from pathlib import Path
from jsonschema import Draft202012Validator
from .datasets import inside, sha256
from .agents.remote_model import strict_json


def audit_inputs(workspace, folder, expected_manifest_sha256):
    workspace = Path(workspace).resolve()
    folder = inside(workspace, folder)
    manifest_path = folder/'manifest.json'
    if sha256(manifest_path) != expected_manifest_sha256:
        raise ValueError('Pinned manifest mismatch')
    manifest = strict_json(manifest_path.read_bytes())
    required = {'README.md', 'case-source.txt', 'source-record.json', 'validation.json'}
    for kind in ('features', 'decision'):
        required.update({kind+'.input.json', kind+'.output.schema.json', 'prompt-'+kind+'.md'})
    if set(manifest['files']) != required:
        raise ValueError('Unexpected pilot file inventory')
    for name, info in manifest['files'].items():
        path = inside(folder, name)
        if path.stat().st_size != info['bytes'] or sha256(path) != info['sha256']:
            raise ValueError('Pilot artifact changed: '+name)
    source = manifest['source']
    original = inside(workspace, source['uri'])
    copy = folder/'case-source.txt'
    if sha256(original) != source['sha256'] or sha256(copy) != source['sha256']:
        raise ValueError('Canonical source differs from pilot')
    text = copy.read_bytes().decode('utf-8')
    record = strict_json((folder/'source-record.json').read_bytes())
    if record['case_id'] != manifest['case_id']:
        raise ValueError('Case ID mismatch')
    fields = {}
    for ref in manifest['references']:
        a, b = ref['char_start'], ref['char_end']
        field = ref['field']
        if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(text)
                or field in fields or ref['subject_id'] != record['case_id']
                or ref['source_id'] != source['source_id'] or ref['role'] != 'source_text'
                or ref['order'] != 0 or record.get(field) != text[a:b]):
            raise ValueError('Source record/reference mismatch')
        fields[field] = (a, b)
    passages = {}
    for kind, field, span_key in [('features', 'facts', 'feature_input_span'),
                                  ('decision', 'decision_text', 'decision_input_span')]:
        passage = strict_json((folder/(kind+'.input.json')).read_bytes())
        a, b = passage['source_start'], passage['source_end']
        if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(text)
                or passage['case_id'] != manifest['case_id']
                or passage['text'] != text[a:b]
                or manifest[span_key] != {'start': a, 'end': b}
                or not fields[field][0] <= a < b <= fields[field][1]):
            raise ValueError('Input passage mismatch: '+kind)
        schema = strict_json((folder/(kind+'.output.schema.json')).read_bytes())
        Draft202012Validator.check_schema(schema)
        if not (folder/('prompt-'+kind+'.md')).read_text().strip():
            raise ValueError('Empty extraction prompt')
        passages[kind] = {'start': a, 'end': b, 'characters': b-a}
    if passages['features']['end'] > passages['decision']['start']:
        raise ValueError('Feature and decision passages overlap or are reversed')
    release = inside(workspace, manifest['release'])
    if sha256(release/'release-manifest.json') != manifest['release_manifest_sha256']:
        raise ValueError('Task7 release manifest changed')
    return {'status': 'technical_checks_passed', 'case_id': manifest['case_id'],
            'manifest_sha256': expected_manifest_sha256, 'files_checked': len(required),
            'references_checked': len(fields), 'passages': passages,
            'model_called': False, 'semantic_review_required': True,
            'leakage_freedom_verified': False, 'verified': False}
