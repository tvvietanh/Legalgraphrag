"""Inventory every pinned Task7 case, then select a bounded construction cohort."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from vnlegal.task7_inputs import CompactRelease, file_sha


def dump(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace', type=Path, required=True)
    p.add_argument('--output', required=True)
    a = p.parse_args()
    release = CompactRelease(a.workspace)
    out = release.path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    counts = Counter(); strata = Counter(); selected = {}
    # Length strata x shard, lowest salted hash, excluding the completed pilot.
    # No split, labels, benchmark or heldout metadata is consulted.
    for name in sorted(release.manifest['files']):
        if not name.startswith('cases/') or not name.endswith('/cases.json'):
            continue
        shard = name.split('/')[1]
        spans = defaultdict(dict)
        for ref in release.rows('cases/' + shard + '/references.json'):
            if ref['field'] in ('facts', 'decision_text'):
                if ref['field'] in spans[ref['subject_id']]:
                    raise ValueError('Duplicate source field')
                spans[ref['subject_id']][ref['field']] = ref
        for row in release.rows(name):
            counts['corpus_records'] += 1
            facts, decision = row.get('facts'), row.get('decision_text')
            if not facts or not decision:
                counts['missing_input'] += 1; continue
            refs = spans[row['case_id']]
            f, d = refs.get('facts'), refs.get('decision_text')
            if (not f or not d or f['source_id'] != d['source_id'] or
                    not 0 <= f['char_start'] < f['char_end'] <= d['char_start'] < d['char_end'] or
                    f['char_end'] - f['char_start'] != len(facts) or
                    d['char_end'] - d['char_start'] != len(decision)):
                counts['invalid_or_overlapping_source_fields'] += 1; continue
            if len(facts.encode()) > 12000 or len(decision.encode()) > 8000:
                counts['outside_bounded_input'] += 1; continue
            if row['case_id'] == 'cbba:59552':
                counts['completed_pilot_excluded'] += 1; continue
            band = 'short' if len(facts) <= 2000 else 'medium' if len(facts) <= 5000 else 'long'
            key = shard + ':' + band
            strata[key] += 1; counts['eligible'] += 1
            rank = hashlib.sha256(('construction-v001:' + row['case_id']).encode()).hexdigest()
            if key not in selected or rank < selected[key]['rank']:
                selected[key] = {'case_id': row['case_id'], 'shard': shard,
                                 'stratum': key, 'rank': rank, 'record': row}
        print(json.dumps({'shard': shard, 'scanned': counts['corpus_records']}), flush=True)
    if counts['corpus_records'] != release.manifest['scope']['case_records']:
        raise ValueError('Corpus count mismatch')
    by_shard = defaultdict(list)
    for item in selected.values():
        by_shard[item['shard']].append(item)
    prepared = []
    for shard, items in sorted(by_shard.items()):
        prefix = 'cases/' + shard
        refs = defaultdict(list)
        ids = {item['case_id'] for item in items}
        for ref in release.rows(prefix + '/references.json'):
            if ref['subject_id'] in ids: refs[ref['subject_id']].append(ref)
        sources = {s['source_id']: s for s in release.rows(prefix + '/sources.json')}
        for item in sorted(items, key=lambda r: r['stratum']):
            record = item.pop('record'); cid = item['case_id']
            fields = {}; source = None
            for kind, field in [('features', 'facts'), ('decision', 'decision_text')]:
                candidates = [r for r in refs[cid] if r['field'] == field]
                if len(candidates) != 1: raise ValueError('Ambiguous field reference')
                ref = candidates[0]; current = sources[ref['source_id']]
                if source is not None and source != current: raise ValueError('Different source files')
                source = current
                raw = release.path(source['uri']).read_bytes()
                if hashlib.sha256(raw).hexdigest() != source['sha256']: raise ValueError('Stale source')
                text = raw.decode('utf-8'); start, end = ref['char_start'], ref['char_end']
                if (ref['order'] != 0 or ref['role'] != 'source_text' or
                        not 0 <= start < end <= len(text) or record[field] != text[start:end]):
                    raise ValueError('Invalid source reference')
                fields[kind] = {'case_id': cid, 'source_start': start, 'source_end': end,
                                'text': record[field]}
            if fields['features']['source_end'] > fields['decision']['source_start']:
                raise ValueError('Facts and decision overlap')
            item.update(source=source, passages=fields, verified=False, cohort='construction')
            prepared.append(item)
    dump(out / 'cohort.json', prepared)
    dump(out / 'statistics.json', {
        'status': 'construction_cohort_selected', 'counts': dict(counts), 'strata': dict(strata),
        'selected': len(prepared), 'selection': 'one lowest salted SHA256 per shard and facts-length band',
        'eligibility': 'facts <=12000 UTF8 bytes, decision <=8000 bytes, both present; pilot excluded',
        'limitations': 'bounded engineering cohort, not representative; no finalized split; not benchmark-safe',
        'hf_source_revision': 'b45aeda06cbba853271106b319e5e516bf252028',
        'release_manifest_sha256': file_sha(release.base / 'release-manifest.json'),
        'cohort_sha256': file_sha(out / 'cohort.json'), 'benchmarks_run': False,
        'model_called': False, 'corpus_modified': False})


if __name__ == '__main__': main()
