"""Freeze the approved 40 Train Dev + (205 Test, 95 Train) split without inference."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from vnlegal.benchmark_sources import collect
from vnlegal.rag.benchmark import DATASET, REVISION, normalized
from vnlegal.rag.corpus import load_corpus
from vnlegal.rag.storage import digest, file_digest, read_json, read_rows, write_json, write_rows


def stratified(rows, count, purpose, seed=20261203):
    groups = {level: [q for q in rows if q['qrel_level'] == level] for level in ('article', 'document')}
    quotas = {k: count * len(v) // len(rows) for k, v in groups.items()}
    order = sorted(groups, key=lambda k: (-(count * len(groups[k]) % len(rows)), k))
    for k in order[:count - sum(quotas.values())]:
        quotas[k] += 1
    selected = []
    for level, group in groups.items():
        selected.extend(sorted(group, key=lambda q: digest([seed, purpose, q['query_id']]))[:quotas[level]])
    return sorted(selected, key=lambda q: digest([seed, purpose, q['query_id']]))


def prepare(root=ROOT):
    root = Path(root)
    old = root / 'data/benchmarks/labor-a-criminal-1200-v001/prepared'
    source = old.parent / 'source'
    output = root / 'data/benchmarks/labor-a-criminal-300-v001/prepared'
    if output.exists():
        from vnlegal.rag.benchmark import load_benchmark
        m, dev = load_benchmark(output, 'dev'); _, test = load_benchmark(output, 'test')
        if (len(dev), len(test), m.get('selection_protocol')) != (40, 300, 'approved-test205-train95-train-dev40-v1'):
            raise ValueError('Existing release differs; never replace it')
        return m
    receipt = read_json(source / 'manifest.json')
    if (receipt['dataset'], receipt['revision']) != (DATASET, REVISION):
        raise ValueError('Unexpected upstream identity')
    _, documents, _ = load_corpus(root / 'data/kb/labor-a-handoff-continuation-v001/combined/corpus')
    reserved = list(read_rows(old / 'dev.jsonl'))
    previous = list(read_rows(old / 'test.jsonl')) + reserved
    original = root / 'data/restored/kb-handoff-v001/data/benchmarks/vilegalexperts-200-v001/prepared-v002/test.jsonl'
    previous += list(read_rows(original))
    seen_q = {digest(normalized(q['question'])) for q in reserved}
    seen_url = {q['source_url'] for q in reserved}
    measured_q = {digest(normalized(q['question'])) for q in previous}
    measured_url = {q['source_url'] for q in previous}
    excluded, pools, counts = Counter(), {}, {}
    for split in ('test', 'dev', 'train'):
        p = source / (split + '.json')
        if file_digest(p) != receipt['files'][p.name]:
            raise ValueError('Upstream hash mismatch: ' + split)
        data = read_json(p)
        pools[split] = collect(data, split, documents, seen_questions=seen_q, seen_links=seen_url, excluded=excluded)
        counts[split] = {'upstream': len(data), 'eligible': len(pools[split])}
        del data
    test = pools['test']
    fresh = [q for q in pools['train'] if digest(normalized(q['question'])) not in measured_q and q['source_url'] not in measured_url]
    if len(test) != 205 or len(fresh) < 135:
        raise ValueError(f'Approved counts unavailable: test={len(test)}, fresh train={len(fresh)}')
    dev = stratified(fresh, 40, 'dev')
    dev_ids = {q['query_id'] for q in dev}
    extra = stratified([q for q in fresh if q['query_id'] not in dev_ids], 95, 'test-train-supplement')
    main = sorted(test + extra, key=lambda q: digest([20261203, 'main-order', q['query_id']]))
    for rows, cohort in ((dev, 'train_dev'), (test, 'upstream_test'), (extra, 'train_supplement')):
        for q in rows:
            q['cohort'] = cohort
            q['previously_exposed'] = digest(normalized(q['question'])) in measured_q or q['source_url'] in measured_url
            q['prior_exposure_kind'] = 'retrieval_or_baseline_evaluation' if q['previously_exposed'] else 'no_local_evaluation_artifact'
    for key in ('query_id', 'source_url'):
        if {q[key] for q in dev} & {q[key] for q in main}:
            raise ValueError('Dev/main overlap: ' + key)
    if {normalized(q['question']) for q in dev} & {normalized(q['question']) for q in main}:
        raise ValueError('Normalized question overlap')
    if len(dev) != 40 or len(main) != 300:
        raise ValueError('Wrong selection size')
    output.mkdir(parents=True)
    write_rows(output / 'dev.jsonl', dev); write_rows(output / 'test.jsonl', main)
    write_rows(output / 'documents.jsonl', [d for d in documents if d['kind'] == 'law'])
    manifest = dict(schema_version='vnlegal.benchmark.v1', dataset=DATASET, revision=REVISION,
        seed=20261203, source_files=receipt['files'], source_counts=counts,
        selection_protocol='approved-test205-train95-train-dev40-v1',
        dev_questions=40, test_questions=300, fresh_train_available=len(fresh),
        upstream_splits=dict(Counter(q['upstream_split'] for q in main)),
        qrel_levels=dict(Counter(q['qrel_level'] for q in main)),
        dev_qrel_levels=dict(Counter(q['qrel_level'] for q in dev)),
        prior_exposure=dict(Counter(q['prior_exposure_kind'] for q in main)),
        tune_exclusion='All historical Dev40 reserved, including all six previously generated QA questions; fresh Train excludes all old 1200/200/40 evaluation IDs, normalized questions and URLs.',
        review_status='upstream_not_locally_reviewed',
        limitations=['Mixed Test/Train research score; report cohorts separately.',
            '205 Test questions include previously measured retrieval/baseline examples; not a new blind holdout.',
            'No fine tuning. Backbone pretraining overlap unknown. No temporal or multi-hop labels.'],
        excluded=dict(excluded), files={n: file_digest(output / n) for n in ('dev.jsonl','test.jsonl','documents.jsonl')})
    manifest['benchmark_id'] = digest(manifest)
    write_json(output / 'manifest.json', manifest, exclusive=True)
    return manifest


def prepare_extension(root=ROOT):
    root=Path(root);main_manifest=prepare(root)
    main=root/'data/benchmarks/labor-a-criminal-300-v001/prepared'
    output=root/'data/benchmarks/labor-a-criminal-extension100-v001/prepared'
    if output.exists():
        from vnlegal.rag.benchmark import load_benchmark
        m,rows=load_benchmark(output,'test')
        if len(rows)!=100 or m.get('parent_benchmark_id')!=main_manifest['benchmark_id']:raise ValueError('Changed extension')
        return m
    old=root/'data/benchmarks/labor-a-criminal-1200-v001/prepared';source=old.parent/'source'
    _,documents,_=load_corpus(root/'data/kb/labor-a-handoff-continuation-v001/combined/corpus')
    reserved=list(read_rows(old/'dev.jsonl'))
    measured=list(read_rows(old/'test.jsonl'))+reserved
    mq={normalized(q['question']) for q in measured};mu={q['source_url'] for q in measured}
    sq={digest(normalized(q['question'])) for q in reserved};su={q['source_url'] for q in reserved}
    receipt=read_json(source/'manifest.json');excluded=Counter();pools={}
    for split in ('test','dev','train'):
        p=source/(split+'.json')
        if file_digest(p)!=receipt['files'][p.name]:raise ValueError('Changed source')
        pools[split]=collect(read_json(p),split,documents,seen_questions=sq,seen_links=su,excluded=excluded)
    used=list(read_rows(main/'dev.jsonl'))+list(read_rows(main/'test.jsonl'))
    uq={normalized(q['question']) for q in used};uu={q['source_url'] for q in used}
    remaining=[q for q in pools['train'] if normalized(q['question']) not in uq and q['source_url'] not in uu]
    fresh=[q for q in remaining if normalized(q['question']) not in mq and q['source_url'] not in mu]
    exposed=[q for q in remaining if q not in fresh]
    if len(fresh)!=15 or len(exposed)<85:raise ValueError('Approved extension counts unavailable')
    selected=fresh+stratified(exposed,85,'extension-prior-retrieval')
    for q in selected:
        prior=normalized(q['question']) in mq or q['source_url'] in mu
        q.update(previously_exposed=prior,cohort='train_extension_prior_retrieval' if prior else 'train_extension_unmeasured',
            prior_exposure_kind='retrieval_or_baseline_evaluation' if prior else 'no_local_evaluation_artifact')
    selected.sort(key=lambda q:digest([20261203,'extension-order',q['query_id']]))
    output.mkdir(parents=True)
    write_rows(output/'test.jsonl',selected)
    import shutil
    for name in ('dev.jsonl','documents.jsonl'):shutil.copyfile(main/name,output/name)
    m=dict(schema_version='vnlegal.benchmark.v1',dataset=DATASET,revision=REVISION,seed=20261203,
        selection_protocol='approved-exploratory-train-extension100-v1',parent_benchmark_id=main_manifest['benchmark_id'],
        dev_questions=40,test_questions=100,upstream_splits={'train':100},
        prior_exposure=dict(Counter(q['prior_exposure_kind'] for q in selected)),
        qrel_levels=dict(Counter(q['qrel_level'] for q in selected)),
        protocol='Exploratory extension, reported separately after primary300; user authorized prior-retrieval exposure.',
        files={n:file_digest(output/n) for n in ('dev.jsonl','test.jsonl','documents.jsonl')})
    m['benchmark_id']=digest(m);write_json(output/'manifest.json',m,exclusive=True)
    return m


def package(root=ROOT):
    root = Path(root); prepare(root)
    folder = root / 'data/transfers/rental-gpu-20261203-v001'
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / 'inputs.tar.gz'
    if archive.exists():
        receipt = read_json(folder / 'archive.json')
        if file_digest(archive) != receipt['sha256']:
            raise ValueError('Existing archive changed')
        return receipt
    tracked = subprocess.check_output(['git','ls-files','-z'], cwd=root).decode().split('\0')
    files = {p for p in tracked if p and (root / p).is_file() and not p.startswith('.git/')}
    for base in ('config/benchmark-gpu-6h-v001.json','scripts/prepare-rental-benchmark.py'):
        files.add(base)
    for base in ('data/kb/labor-a-handoff-continuation-v001/combined/corpus',
                 'data/kb/labor-a-handoff-bge-index-v001',
                 'data/restored/kb-handoff-v001/data/models/bge-m3-xenova-int8-4de132583038',
                 'data/benchmarks/labor-a-criminal-300-v001/prepared'):
        files.update(p.relative_to(root).as_posix() for p in (root / base).rglob('*') if p.is_file())
    files.add('data/kb/labor-a-handoff-semantic-kb-v001/bound-candidate.json')
    inventory = {p: {'sha256': file_digest(root / p), 'bytes': (root / p).stat().st_size} for p in sorted(files)}
    write_json(folder / 'inventory.json', inventory, exclusive=True)
    with tarfile.open(archive.with_suffix('.partial'), 'w:gz', compresslevel=1) as tar:
        for p in sorted(files): tar.add(root / p, arcname=p, recursive=False)
        tar.add(folder / 'inventory.json', arcname='rental-input-inventory.json')
    archive.with_suffix('.partial').rename(archive)
    result = {'sha256': file_digest(archive), 'bytes': archive.stat().st_size, 'files': len(files),
        'git_head': subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()}
    write_json(folder / 'archive.json', result, exclusive=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare','package','extension'])
    args = parser.parse_args()
    print(json.dumps(prepare() if args.action == 'prepare' else prepare_extension() if args.action=='extension' else package(), indent=2, ensure_ascii=True))
