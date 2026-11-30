"""Lossless source spans and immutable corpus snapshots shared by all systems."""
import hashlib
from pathlib import Path
from .storage import digest, file_digest, read_json, read_rows, write_json, write_rows


def chunks(document, size=1800, overlap=200):
    if type(size) is not int or type(overlap) is not int or not 0 <= overlap < size:
        raise ValueError('Require 0 <= overlap < chunk size')
    text = document['text']
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = max(text.rfind('\n', start + size // 2, end),
                           text.rfind('. ', start + size // 2, end))
            if boundary > start:
                end = boundary + 1
        content = text[start:end]
        if content.strip():
            yield dict(chunk_id='chunk:' + digest([document['source_id'], start, end, content]),
                       source_id=document['source_id'], start=start, end=end, text=content,
                       text_sha256=hashlib.sha256(text.encode()).hexdigest(), kind=document['kind'],
                       case_id=document.get('case_id'), matter_group_id=document.get('matter_group_id'),
                       verified=document['verified'], entity_ids=document.get('entity_ids', []))
        if end == len(text):
            break
        start = max(start + 1, end - overlap)


def build_corpus(documents, output, *, size=1800, overlap=200, excluded_case_ids=(),
                 excluded_group_ids=(), metadata=None):
    output = Path(output)
    if output.exists():
        raise FileExistsError('Choose a new immutable corpus output')
    docs, seen, texts = [], set(), set()
    excluded_cases, excluded_groups = set(excluded_case_ids), set(excluded_group_ids)
    for raw in documents:
        d = dict(raw)
        if {'gold', 'gold_answers', 'question', 'answer', 'gold_source_ids'} & set(d):
            raise ValueError('Benchmark answers/questions cannot enter corpus documents')
        for key in ('source_id', 'text', 'kind'):
            if not isinstance(d.get(key), str) or not d[key].strip():
                raise ValueError('Missing document ' + key)
        if d['source_id'] in seen:
            raise ValueError('Duplicate source ID')
        seen.add(d['source_id'])
        if type(d.get('verified')) is not bool:
            raise ValueError('verified must be explicit; extraction success is not legal review')
        if d.get('split', 'corpus') not in ('corpus', 'graph'):
            raise ValueError('Only corpus/graph documents may enter the KB')
        if d.get('case_id') in excluded_cases or d.get('matter_group_id') in excluded_groups:
            raise ValueError('Held-out case or matter in corpus')
        if d['kind'] != 'law' and not d.get('matter_group_id'):
            raise ValueError('Case documents need matter_group_id for leakage control')
        d['text_sha256'] = hashlib.sha256(d['text'].encode()).hexdigest()
        # Identical law sources can be aliases; source IDs are retained for qrels.
        texts.add(d['text_sha256'])
        docs.append(d)
    if not docs:
        raise ValueError('Empty corpus')
    output.mkdir(parents=True)
    write_rows(output / 'documents.jsonl', sorted(docs, key=lambda d: d['source_id']))
    count = 0
    def generated():
        nonlocal count
        for d in sorted(docs, key=lambda d: d['source_id']):
            for c in chunks(d, size, overlap):
                count += 1
                yield c
    write_rows(output / 'chunks.jsonl', generated())
    manifest = dict(schema_version='vnlegal.rag-corpus.v1', documents=len(docs), chunks=count,
                    unique_texts=len(texts), chunk_size_chars=size, overlap_chars=overlap,
                    excluded_case_ids=sorted(excluded_cases), excluded_group_ids=sorted(excluded_groups),
                    metadata=metadata or {}, files={name: file_digest(output / name)
                    for name in ('documents.jsonl', 'chunks.jsonl')})
    manifest['snapshot_id'] = digest(manifest)
    write_json(output / 'manifest.json', manifest, exclusive=True)
    return manifest


def load_corpus(path):
    path = Path(path)
    manifest = read_json(path / 'manifest.json')
    if manifest.get('schema_version') != 'vnlegal.rag-corpus.v1':
        raise ValueError('Unknown corpus schema')
    unsigned = {k: v for k, v in manifest.items() if k != 'snapshot_id'}
    if digest(unsigned) != manifest['snapshot_id']:
        raise ValueError('Changed corpus manifest')
    for name in ('documents.jsonl', 'chunks.jsonl'):
        if file_digest(path / name) != manifest['files'][name]:
            raise ValueError('Changed corpus file: ' + name)
    return manifest, list(read_rows(path / 'documents.jsonl')), list(read_rows(path / 'chunks.jsonl'))


def compact_documents(release, *, case_ids=()):
    """Import selected raw cases plus laws, without treating model labels as verified."""
    release = Path(release)
    manifest = read_json(release / 'release-manifest.json')
    requested = set(case_ids)
    for rel in sorted(manifest['files']):
        if rel == 'laws/legal_units.json':
            for r in read_json(release / rel):
                if r.get('text', '').strip():
                    yield dict(source_id='compact:' + r['unit_id'] + ':' + r['snapshot_id'],
                               text=r['text'], kind='law', verified=False, split='corpus',
                               document_id=r['document_id'], article=r['article'],
                               law_version=r['snapshot_id'], entity_ids=[r['document_id'], r['unit_id']])
        elif requested and rel.startswith('cases/') and rel.endswith('/cases.json'):
            for r in read_json(release / rel):
                if r['case_id'] in requested:
                    # Group mapping must be supplied by the caller, not inferred from case number.
                    yield dict(source_id='compact:' + r['case_id'], case_id=r['case_id'],
                               text='\n\n'.join(r.get(k) or '' for k in ('facts', 'reasoning', 'decision_text')),
                               kind='case', verified=False, split='corpus')
