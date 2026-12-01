"""Pinned ViLegalExperts adapter. Gold answers never enter the retrieval corpus."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import quote
from urllib.request import build_opener
from ..ipv4_transport import IPv4HTTPSHandler
from .storage import digest, file_digest, read_json, write_json, write_rows

DATASET = 'DatNguyenAIML/ViLegalExperts'
REVISION = '0bb255d8016b3bb8829d5b4b55e8719fd847e034'


def normalized(text):
    return ' '.join(unicodedata.normalize('NFC', text or '').casefold().split())


def source_id(context):
    return 'vle:law:' + digest([normalized(context.get('Số hiệu:')),
                               normalized(context.get('document')), context.get('điều'),
                               context.get('content')])


def criminal(context):
    title = normalized(context.get('document'))
    return 'bộ luật hình sự' in title and 'tố tụng' not in title


def download_source(output, revision=REVISION):
    if not re.fullmatch('[0-9a-f]{40}', revision):
        raise ValueError('Pin a 40-character dataset commit')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    opener = build_opener(IPv4HTTPSHandler())
    files = ['README.md', 'QA_single_context/test_data.json',
             'structured-single-hop-IR_single_context/test_data.json']
    for name in files:
        path = output / name
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            url = f'https://huggingface.co/datasets/{DATASET}/resolve/{revision}/{quote(name)}'
            with opener.open(url, timeout=30) as response:
                content = response.read(100 * 1024 * 1024 + 1)
            if len(content) > 100 * 1024 * 1024:
                raise ValueError('Dataset file exceeds download cap')
            with path.open('xb') as stream:
                stream.write(content)
    receipt = dict(dataset=DATASET, revision=revision,
                   files={name: file_digest(output / name) for name in files},
                   fetched_at=datetime.now(timezone.utc).isoformat(),
                   license_status='README has citation but no explicit data license; review before redistribution')
    receipt_path = output / 'download-manifest.json'
    if receipt_path.exists():
        old = read_json(receipt_path)
        if old['revision'] != revision or old['files'] != receipt['files']:
            raise ValueError('Downloaded source changed; use a new output')
        return old
    write_json(receipt_path, receipt, exclusive=True)
    return receipt


def prepare(source, output, *, count=200, dev_count=40, seed=20261130, legal_units=None):
    if count < 1 or dev_count < 0:
        raise ValueError('Invalid benchmark size')
    source, output = Path(source), Path(output)
    if output.exists():
        raise FileExistsError('Use a new benchmark release')
    receipt = read_json(source / 'download-manifest.json')
    for name, sha in receipt['files'].items():
        if file_digest(source / name) != sha:
            raise ValueError('Changed pinned benchmark source')
    data = read_json(source / 'QA_single_context/test_data.json')
    if not isinstance(data, dict):
        raise ValueError('Expected upstream ID-keyed QA objects')
    documents, eligible, excluded = {}, [], Counter()
    article_map, document_ids = {}, set()
    if legal_units is not None:
        from ..law_context import joined_articles
        for u in joined_articles(read_json(legal_units)):
            if u.get('type') != 'article' or not isinstance(u.get('text'), str) or not u['text'].strip():
                continue
            sid = 'compact:' + u['unit_id']
            key = (normalized(u['document_id']), str(u['article']).strip())
            if key in article_map:
                raise ValueError('Multiple law versions for one article; supply an explicitly selected legal corpus')
            article_map[key] = sid
            document_ids.add(normalized(u['document_id']))
            documents[sid] = dict(source_id=sid, kind='law', split='corpus', verified=False,
                text=u['text'], title=u.get('title'), article=str(u['article']), document_id=u['document_id'],
                law_version=u['snapshot_id'], temporal_status='unreviewed',
                entity_ids=['document:' + normalized(u['document_id'])])
    seen_questions, seen_links = set(), set()
    for upstream_id, r in sorted(data.items()):
        if not {'question', 'answer', 'contexts', 'link'} <= set(r):
            raise ValueError('Upstream schema changed')
        contexts = r['contexts']
        if not isinstance(contexts, dict):
            raise ValueError('Upstream contexts must be keyed objects')
        valid_contexts = []
        for c in contexts.values():
            if not isinstance(c, dict) or not isinstance(c.get('content'), str) or not c['content'].strip():
                continue
            if re.fullmatch(r'context_\d+\.json', c['content'].strip()):
                if legal_units is None:
                    raise ValueError('Upstream content is a filename, not evidence text; provide --legal-units to map local law')
                valid_contexts.append(c)
                continue
            sid = source_id(c)
            if legal_units is None:
                documents.setdefault(sid, dict(source_id=sid, kind='law', split='corpus', verified=False,
                text=c['content'], title=c.get('document'), article=c.get('điều'),
                document_number=c.get('Số hiệu:'), source_url=c.get('link'),
                effective_from_raw=c.get('Ngày hiệu lực:'), temporal_status='unreviewed',
                entity_ids=['law-document:' + digest([normalized(c.get('Số hiệu:')),
                                                    normalized(c.get('document'))])]))
            valid_contexts.append(c)
        if not valid_contexts or len(valid_contexts) != len(contexts):
            excluded['missing_context'] += 1
            continue
        # Strict substantive criminal-law pilot; do not label by words in the answer.
        if not all(criminal(c) for c in valid_contexts):
            excluded['outside_strict_criminal_scope'] += 1
            continue
        if not all(isinstance(r[k], str) and r[k].strip() for k in ('question', 'answer', 'link')):
            excluded['missing_question_answer_or_link'] += 1
            continue
        qrels, levels = [], set()
        if legal_units is not None:
            for c in valid_contexts:
                doc, article = normalized(c.get('Số hiệu:')), str(c.get('điều') or '').strip()
                if article and (doc, article) in article_map:
                    qrels.append(article_map[doc, article])
                    levels.add('article')
                elif not article and doc in document_ids:
                    qrels.append('document:' + doc)
                    levels.add('document')
                else:
                    break
            if len(qrels) != len(valid_contexts) or len(levels) != 1:
                excluded['unmapped_or_mixed_granularity_legal_evidence'] += 1
                continue
        else:
            qrels = [source_id(c) for c in valid_contexts]
            levels = {'article'}
        qhash = digest(normalized(r['question']))
        if qhash in seen_questions or r['link'] in seen_links:
            excluded['duplicate_question_or_consultation'] += 1
            continue
        seen_questions.add(qhash)
        seen_links.add(r['link'])
        eligible.append(dict(query_id='vle:qa:test:' + str(upstream_id), question=r['question'],
            task='legal_qa', gold_answers=[r['answer']], gold_source_ids=sorted(set(qrels)),
            qrel_level=next(iter(levels)),
            evidence_document_titles=[c.get('document') for c in valid_contexts],
            source_url=r['link'], domain='criminal_substantive', event_date=None,
            excluded_case_ids=[], excluded_group_ids=[], label_review_status='upstream_not_locally_reviewed',
            upstream_split='test', upstream_id=str(upstream_id)))
    eligible.sort(key=lambda r: digest([seed, r['query_id']]))
    if len(eligible) < count + dev_count:
        raise ValueError(f'Only {len(eligible)} unique eligible questions; need {count + dev_count}')
    test, dev = eligible[:count], eligible[count:count + dev_count]
    output.mkdir(parents=True)
    write_rows(output / 'test.jsonl', test)
    write_rows(output / 'dev.jsonl', dev)
    # All available QA-test legal contexts are shared background, not a 200-gold-only corpus.
    write_rows(output / 'documents.jsonl', sorted(documents.values(), key=lambda d: d['source_id']))
    report = dict(schema_version='vnlegal.benchmark.v1', dataset=DATASET, revision=receipt['revision'],
        source_files=receipt['files'], seed=seed, upstream_rows=len(data), eligible_unique=len(eligible),
        test_questions=len(test), dev_questions=len(dev), excluded=dict(excluded),
        domains=dict(Counter(r['domain'] for r in test)),
        law_titles=dict(Counter(title for r in test for title in r['evidence_document_titles'])),
        qrel_levels=dict(Counter(r['qrel_level'] for r in test)),
        corpus_documents=len(documents), corpus_scope='pinned local compact law articles' if legal_units else 'all legal contexts available in upstream QA test split',
        legal_units_sha256=file_digest(legal_units) if legal_units else None,
        protocol='local criminal pilot; NOT the official full-corpus ViLegalExperts score',
        leakage_policy='QA/answers excluded from KB; statutory evidence is allowed; consultation URLs disjoint',
        development_policy='local dev carved from upstream test; reserved local test must not be tuned on',
        temporal_policy='event_date absent; do not infer offense date from publication/effective date',
        review_status='automatically_filtered_requires_human_review',
        license_status=receipt['license_status'],
        files={name: file_digest(output / name) for name in ('test.jsonl', 'dev.jsonl', 'documents.jsonl')})
    report['benchmark_id'] = digest(report)
    write_json(output / 'manifest.json', report, exclusive=True)
    return report


def load_benchmark(path, split='test'):
    from .storage import read_rows
    path = Path(path)
    manifest = read_json(path / 'manifest.json')
    if manifest.get('schema_version') != 'vnlegal.benchmark.v1':
        raise ValueError('Unsupported benchmark')
    if digest({k: v for k, v in manifest.items() if k != 'benchmark_id'}) != manifest['benchmark_id']:
        raise ValueError('Changed benchmark manifest')
    name = split + '.jsonl'
    if split not in ('dev', 'test') or file_digest(path / name) != manifest['files'][name]:
        raise ValueError('Changed benchmark split')
    rows = list(read_rows(path / name))
    if len({r['query_id'] for r in rows}) != len(rows):
        raise ValueError('Duplicate benchmark query')
    return manifest, rows
