"""Conservative local extension of the restored corpus, with no review promotion."""
from pathlib import Path
import shutil
import subprocess
import sys

from .common_corpus import build as build_common
from .kb_final_check import finalize
from .kb_preparation import prepare
from .rag.corpus import build_corpus, load_corpus
from .rag.storage import file_digest, read_json, read_rows, write_json, write_rows


def seal(directory):
    directory = Path(directory)
    write_json(directory / 'manifest.json', dict(files={p.relative_to(directory).as_posix(): file_digest(p)
        for p in sorted(directory.rglob('*')) if p.is_file() and p.name != 'manifest.json'}), exclusive=True)


def extend(restored, output):
    restored, output = Path(restored).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    old = restored / 'data/kb/labor-a-common-corpus-20261201-v002'
    new_snapshot = restored / 'data/kb/labor-a-new-pass-snapshot-20261201-v001'
    old_snapshot = restored / 'data/kb/labor-a-pass-snapshot-20261201-v001'
    old_cases = {r['case_id'] for r in read_rows(old_snapshot / 'cases.jsonl')}
    new_cases = list(read_rows(new_snapshot / 'cases.jsonl'))
    if old_cases.intersection(r['case_id'] for r in new_cases):
        raise ValueError('Snapshot case IDs overlap; resolve before combining')
    checks = output / 'new-final-checks'
    if not (checks / 'manifest.json').exists():
        if checks.exists():
            raise ValueError('Incomplete final checks retained; use a new output')
        # Execute the snapshot's validator in an isolated package, leaving the checkout untouched.
        code = Path(__file__).resolve().parents[2]
        validator = output / 'validator-workspace'
        if not validator.exists():
            shutil.copytree(code / 'src/vnlegal', validator / 'src/vnlegal',
                            ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            shutil.copytree(code / 'schemas', validator / 'schemas')
            for name, checksum in read_json(new_snapshot / 'manifest.json')['validator_files'].items():
                frozen = new_snapshot / name
                if file_digest(frozen) != checksum:
                    raise ValueError('Frozen validator changed')
                shutil.copyfile(frozen, validator / 'src/vnlegal' / frozen.name)
        script = 'import sys; sys.path.insert(0,sys.argv[1]); from vnlegal.kb_final_check import finalize; finalize(sys.argv[2],sys.argv[3])'
        subprocess.run([sys.executable,'-X','utf8','-c',script,str(validator / 'src'),str(new_snapshot),str(checks)],check=True)
        seal(checks)
        write_json(checks / 'artifact-manifest.json', dict(files=[dict(path='final-checks.jsonl',
            sha256=file_digest(checks / 'final-checks.jsonl'))]), exclusive=True)
    selection = output / 'new-selection'
    if not selection.exists():
        selection.mkdir()
        (selection / 'included-case-ids.txt').write_text(''.join(r['case_id']+'\n' for r in new_cases), encoding='utf-8')
        (selection / 'excluded-case-ids.txt').write_text('', encoding='utf-8')
        seal(selection)
    policy = output / 'new-policy'
    if not (policy / 'manifest.json').exists():
        prepare(new_snapshot, selection, checks / 'final-checks.jsonl', policy)
        seal(policy)
    new = output / 'new-common'
    if not (new / 'manifest.json').exists():
        # The original law package already carries the complete 844 literal articles.
        build_common(output.parent.parent.parent, new_snapshot, selection, policy,
                     restored / 'data/kb/legal-article-contexts-20261201-v001', new, output / 'new-deferred')
        seal(new)
    combined = output / 'combined'
    if not combined.exists():
        _, old_docs, _ = load_corpus(old / 'corpus')
        _, new_docs, _ = load_corpus(new / 'corpus')
        by_source = {d['source_id']: d for d in old_docs}
        held, included_new = [], set()
        for d in new_docs:
            if d['source_id'] in by_source:
                if d['kind'] == 'case':
                    held.append(dict(case_id=d['case_id'], reason='shared_source_pending_review'))
                elif d['text'] != by_source[d['source_id']]['text']:
                    raise ValueError('Conflicting law text at the same source ID')
                continue
            by_source[d['source_id']] = d
            if d['kind'] == 'case':
                included_new.add(d['case_id'])
        combined.mkdir()
        manifest = build_corpus(by_source.values(), combined / 'corpus',
            excluded_case_ids=['cbba:334160','cbba:70512'],
            metadata=dict(scope='criminal_qa_candidate_research', production_ready=False,
                matter_groups_verified=False, source_packages=[str(old),str(new)]))
        records = list(read_rows(old / 'extraction-records.jsonl'))
        records.extend(r for r in read_rows(new / 'extraction-records.jsonl') if r['case_id'] in included_new)
        write_rows(combined / 'extraction-records.jsonl', records)
        write_rows(combined / 'cross-snapshot-pending.jsonl', held)
        write_json(combined / 'report.json', dict(total_snapshot_cases=len(old_cases)+len(new_cases),
            cases=len(records), new_cases_added=len(included_new), cross_snapshot_pending=len(held),
            chunks=manifest['chunks'], law_documents=sum(d['kind']=='law' for d in by_source.values()),
            technical_review_only=True, human_review_approved=False, production_ready=False,
            extraction_started=False, paid_api_calls=0))
        seal(combined)
    return combined
