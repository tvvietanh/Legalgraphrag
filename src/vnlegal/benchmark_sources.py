"""Pinned public QA acquisition and a separately versioned criminal research split."""
from collections import Counter
import json
from pathlib import Path
from .rag.benchmark import DATASET, REVISION, criminal, normalized
from .rag.storage import digest, file_digest, read_json, read_rows, write_json, write_rows

PUBLIC_FILES = {
    'train': (443158361, '70095b24104ba271feb1c84a26368e757ca74fb8629760797e92dad2ef68bbb0'),
    'dev': (55311667, '40ea2f580ec3bd82992d9761310305419e65d68c24257d34cfafd58de55403c2'),
    'test': (55575001, '8c1fbb881ffda920b1f6111271c651cc409704302651814bd654c227a076477b'),
}


def acquire(directory):
    """GET public, immutable assets. Never read credentials or replace existing files."""
    import httpx
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with httpx.Client(transport=httpx.HTTPTransport(local_address='0.0.0.0'), trust_env=False,
                      follow_redirects=True, timeout=180) as client:
        for split, (size, checksum) in PUBLIC_FILES.items():
            path = directory / (split + '.json')
            if path.exists():
                if path.stat().st_size != size or file_digest(path) != checksum:
                    raise ValueError('Existing public source changed: ' + split)
                continue
            partial = directory / (split + '.partial')
            if partial.exists():
                raise ValueError('Partial download retained; inspect before retry: ' + split)
            url = f'https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}/QA_single_context/{split}_data.json'
            with client.stream('GET', url) as response:
                response.raise_for_status()
                with partial.open('xb') as stream:
                    for block in response.iter_bytes(1024 * 1024):
                        stream.write(block)
                        if stream.tell() > size:
                            raise ValueError('Public source exceeded pinned size')
            if partial.stat().st_size != size or file_digest(partial) != checksum:
                raise ValueError('Public source checksum mismatch: ' + split)
            partial.rename(path)
            print(json.dumps(dict(event='public_source_verified', split=split, bytes=size)), flush=True)
    manifest = dict(dataset=DATASET, revision=REVISION,
                    files={s + '.json': v[1] for s, v in PUBLIC_FILES.items()}, paid_api_calls=0)
    path = directory / 'manifest.json'
    if path.exists() and read_json(path) != manifest:
        raise ValueError('Public source manifest changed')
    if not path.exists():
        write_json(path, manifest, exclusive=True)
    return manifest


def collect(data, split, documents, *, seen_questions, seen_links, excluded):
    article_map = {(normalized(d['document_id']), str(d['article']).strip()): d['source_id']
                   for d in documents if d['kind'] == 'law'}
    document_ids = {key[0] for key in article_map}
    result = []
    for upstream_id, row in sorted(data.items()):
        contexts = row.get('contexts')
        if not isinstance(contexts, dict) or not contexts or not all(isinstance(c, dict) and criminal(c) for c in contexts.values()):
            excluded['outside_strict_criminal_scope'] += 1
            continue
        if not all(isinstance(row.get(k), str) and row[k].strip() for k in ('question', 'answer', 'link')):
            excluded['missing_question_answer_or_link'] += 1
            continue
        qrels, levels = [], set()
        for context in contexts.values():
            doc = normalized(context.get('Số hiệu:'))
            article = str(context.get('điều') or '').strip()
            if article and (doc, article) in article_map:
                qrels.append(article_map[doc, article]); levels.add('article')
            elif not article and doc in document_ids:
                qrels.append('document:' + doc); levels.add('document')
            else:
                break
        if len(qrels) != len(contexts) or len(levels) != 1:
            excluded['unmapped_or_mixed_granularity'] += 1
            continue
        key, link = digest(normalized(row['question'])), row['link'].strip()
        if key in seen_questions or link in seen_links:
            excluded['duplicate_or_reserved_dev'] += 1
            continue
        seen_questions.add(key); seen_links.add(link)
        result.append(dict(query_id=f'vle:qa:{split}:{upstream_id}', question=row['question'],
            gold_answers=[row['answer']], gold_source_ids=sorted(set(qrels)), qrel_level=next(iter(levels)),
            source_url=link, upstream_split=split, upstream_id=str(upstream_id), event_date=None,
            domain='criminal_substantive', task='legal_qa', excluded_case_ids=[], excluded_group_ids=[],
            label_review_status='upstream_not_locally_reviewed'))
    return result


def prepare(source, corpus, original, output, *, target=1200, seed=20261202):
    source, corpus, original, output = map(Path, (source, corpus, original, output))
    if output.exists():
        raise FileExistsError('Use a new benchmark release')
    from .rag.corpus import load_corpus
    _, documents, _ = load_corpus(corpus)
    receipt = read_json(source / 'manifest.json')
    if receipt['dataset'] != DATASET or receipt['revision'] != REVISION:
        raise ValueError('Unexpected source revision')
    dev = list(read_rows(original / 'dev.jsonl'))
    old_test = list(read_rows(original / 'test.jsonl'))
    seen_questions = {digest(normalized(q['question'])) for q in dev}
    seen_links = {q['source_url'] for q in dev}
    old_hashes = {digest(normalized(q['question'])) for q in old_test}
    excluded, counts, eligible = Counter(), {}, []
    # Test takes precedence over training duplicates; no training of the generator is performed.
    for split in ('test', 'dev', 'train'):
        path = source / (split + '.json')
        if file_digest(path) != receipt['files'][path.name]:
            raise ValueError('Changed pinned QA split')
        data = read_json(path)
        selected = collect(data, split, documents, seen_questions=seen_questions,
                           seen_links=seen_links, excluded=excluded)
        counts[split] = dict(upstream=len(data), eligible=len(selected))
        eligible.extend(selected)
        del data
    eligible.sort(key=lambda q: digest([seed, q['query_id']]))
    test = eligible[:target]
    for q in test:
        q['previously_exposed'] = digest(normalized(q['question'])) in old_hashes
    output.mkdir(parents=True)
    write_rows(output / 'test.jsonl', test)
    write_rows(output / 'dev.jsonl', dev)
    write_rows(output / 'documents.jsonl', [d for d in documents if d['kind'] == 'law'])
    manifest = dict(schema_version='vnlegal.benchmark.v1', dataset=DATASET, revision=REVISION,
        seed=seed, source_files=receipt['files'], source_counts=counts, eligible_unique=len(eligible),
        requested_test_questions=target, test_questions=len(test), dev_questions=len(dev),
        target_minimum_met=len(test) >= 800, excluded=dict(excluded),
        qrel_levels=dict(Counter(q['qrel_level'] for q in test)),
        upstream_splits=dict(Counter(q['upstream_split'] for q in test)),
        previously_exposed=sum(q['previously_exposed'] for q in test),
        review_status='upstream_not_locally_reviewed',
        protocol='Local criminal research evaluation across upstream splits; not official upstream test score.',
        training_policy='No fine-tuning; upstream train examples are evaluation candidates, prior backbone exposure unknown.',
        corpus_policy='Law background only; QA questions/answers/qrels never enter retrieval corpus.',
        files={name:file_digest(output / name) for name in ('test.jsonl','dev.jsonl','documents.jsonl')})
    manifest['benchmark_id'] = digest(manifest)
    write_json(output / 'manifest.json', manifest, exclusive=True)
    return manifest
