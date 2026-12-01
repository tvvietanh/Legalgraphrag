"""Reproducible sparse/dense vector indexes and bounded graph expansion.

TF-IDF is an explicitly labelled lexical vector diagnostic. It must never be
reported as a BGE/dense embedding experiment. Dense providers are pinned inputs.
"""
from collections import Counter, defaultdict
import math
from pathlib import Path
import re
import unicodedata
from .corpus import load_corpus
from .storage import digest, file_digest, read_json, write_json
from ..graph import GraphSnapshot


def tokens(text):
    return re.findall(r'\w+', unicodedata.normalize('NFC', text).casefold())


def unit(vector):
    if not isinstance(vector, list) or not vector or not all(
            type(x) in (float, int) and math.isfinite(x) for x in vector):
        raise ValueError('Expected finite embedding vector')
    norm = math.hypot(*vector)
    if not norm or not math.isfinite(norm):
        raise ValueError('Embedding norm invalid')
    return [x / norm for x in vector]


def build_index(corpus, output, *, embedding=None):
    manifest, docs, chunks = load_corpus(corpus)
    output = Path(output)
    if output.exists():
        raise FileExistsError('Choose a new index snapshot')
    if embedding is not None and (not getattr(embedding, 'model_id', None)
                                  or not getattr(embedding, 'revision', None)):
        raise ValueError('Dense embedding identity and revision must be pinned')
    data = dict(schema_version='vnlegal.rag-index.v1', corpus_snapshot=manifest['snapshot_id'],
                chunk_ids=[c['chunk_id'] for c in chunks])
    if embedding is None:
        counts = [Counter(tokens(c['text'])) for c in chunks]
        df = Counter(t for count in counts for t in count)
        idf = {t: math.log((1 + len(chunks)) / (1 + n)) + 1 for t, n in df.items()}
        postings = defaultdict(list)
        for i, count in enumerate(counts):
            weights = {t: (1 + math.log(n)) * idf[t] for t, n in count.items()}
            norm = math.sqrt(sum(v * v for v in weights.values())) or 1
            for t, value in weights.items():
                postings[t].append([i, value / norm])
        data.update(backend='tfidf', model_id='vnlegal.tfidf-unicode-words', revision='1',
                    idf=idf, postings=dict(postings), scientific_status='lexical_diagnostic')
    else:
        many=getattr(embedding,'embed_many',None)
        encoded=many([c['text'] for c in chunks]) if many else [embedding.embed(c['text']) for c in chunks]
        if len(encoded)!=len(chunks):raise ValueError('Embedding count differs from chunks')
        vectors = [unit(v) for v in encoded]
        if len({len(v) for v in vectors}) != 1:
            raise ValueError('Embedding dimensions changed')
        data.update(backend='dense', model_id=embedding.model_id, revision=embedding.revision,
                    vectors=vectors, scientific_status='dense_baseline')
    # Source/paragraph/entity links are query-independent and never built from gold answers.
    source_members, entity_members = defaultdict(list), defaultdict(list)
    for i, c in enumerate(chunks):
        source_members[c['source_id']].append(i)
        for entity in c.get('entity_ids', []):
            entity_members[entity].append(i)
    data['source_members'] = dict(source_members)
    data['entity_members'] = dict(entity_members)
    data['index_id'] = digest(data)
    output.mkdir(parents=True)
    write_json(output / 'index.json', data, exclusive=True)
    graph = GraphSnapshot(metadata=dict(layer='naive-source-entity',
        corpus_snapshot=manifest['snapshot_id'], production_ready=False,
        semantics='Source/chunk/entity co-membership only; no inferred legal applicability'))
    for d in docs:
        graph.add_node(dict(id=d['source_id'], type='Source', verified=False,
            properties={'kind': d['kind']}, provenance=[{'source_id': d['source_id']}]))
    for c in chunks:
        provenance = [dict(source_id=c['source_id'], evidence=[dict(source_id=c['source_id'],
            start=c['start'], end=c['end'], quote=c['text'], text_sha256=c['text_sha256'])])]
        graph.add_node(dict(id=c['chunk_id'], type='Chunk', verified=False,
            properties={'start': c['start'], 'end': c['end']}, provenance=provenance))
        graph.add_edge(dict(source=c['source_id'], target=c['chunk_id'], type='HAS_CHUNK',
            verified=False, provenance=provenance))
    for entity, indices in data['entity_members'].items():
        node_id = 'entity:' + digest(entity)
        graph.add_node(dict(id=node_id, type='Entity', verified=False, properties={'label': entity},
            provenance=[{'source_id': chunks[i]['source_id']} for i in sorted(set(indices))]))
        for i in indices:
            graph.add_edge(dict(source=chunks[i]['chunk_id'], target=node_id, type='MENTIONS',
                verified=False, provenance=[{'source_id': chunks[i]['source_id']}]))
    graph.save(output / 'naive-graph.json')
    write_json(output / 'manifest.json', dict(index_id=data['index_id'], backend=data['backend'],
        model_id=data['model_id'], revision=data['revision'], corpus_snapshot=data['corpus_snapshot'],
        chunks=len(chunks), index_sha256=file_digest(output / 'index.json'),
        naive_graph_sha256=file_digest(output / 'naive-graph.json')), exclusive=True)
    return data['index_id']


class Retriever:
    def __init__(self, corpus, index, *, embedding=None):
        self.manifest, self.documents, self.chunks = load_corpus(corpus)
        self.data = read_json(Path(index) / 'index.json')
        receipt = read_json(Path(index) / 'manifest.json')
        if receipt['index_sha256'] != file_digest(Path(index) / 'index.json'):
            raise ValueError('Changed index file')
        if digest({k: v for k, v in self.data.items() if k != 'index_id'}) != self.data['index_id']:
            raise ValueError('Changed index identity')
        if self.data['corpus_snapshot'] != self.manifest['snapshot_id'] or self.data['chunk_ids'] != [c['chunk_id'] for c in self.chunks]:
            raise ValueError('Index/corpus mismatch')
        if self.data['backend'] == 'dense' and (embedding is None or
                (embedding.model_id, embedding.revision) != (self.data['model_id'], self.data['revision'])):
            raise ValueError('Query embedding must match the indexed model/revision')
        self.embedding = embedding
        self.dense_matrix = None
        if self.data['backend']=='dense':
            try:
                import numpy as np
                self.dense_matrix=np.asarray(self.data['vectors'],dtype=np.float64)
            except ImportError:pass
        self.chunk_by_id = {c['chunk_id']: c for c in self.chunks}
        self.sources = {d['source_id']: d for d in self.documents}

    def _scores(self, question):
        scores = defaultdict(float)
        if self.data['backend'] == 'tfidf':
            weights = {t: (1 + math.log(n)) * self.data['idf'][t]
                       for t, n in Counter(tokens(question)).items() if t in self.data['idf']}
            norm = math.sqrt(sum(v * v for v in weights.values())) or 1
            for t, weight in weights.items():
                for i, value in self.data['postings'][t]:
                    scores[i] += weight / norm * value
        else:
            query = unit(getattr(self.embedding,'embed_query',self.embedding.embed)(question))
            if self.dense_matrix is not None:
                if self.dense_matrix.shape[1]!=len(query):raise ValueError('Query embedding dimensions changed')
                values=self.dense_matrix @ query
                return dict(enumerate(float(x) for x in values))
            for i, vector in enumerate(self.data['vectors']):
                if len(vector) != len(query):
                    raise ValueError('Query embedding dimensions changed')
                scores[i] = sum(a * b for a, b in zip(query, vector))
        return scores

    def retrieve(self, question, *, top_k=5, graph=False, max_neighbors=30,
                 excluded_case_ids=(), excluded_group_ids=()):
        if type(top_k) is not int or top_k < 1 or max_neighbors < 1:
            raise ValueError('Retrieval bounds must be positive')
        cases, groups = set(excluded_case_ids), set(excluded_group_ids)
        def allowed(i):
            c = self.chunks[i]
            return c.get('case_id') not in cases and c.get('matter_group_id') not in groups
        scores = self._scores(question)
        ranked = sorted((i for i in scores if allowed(i)), key=lambda i: (-scores[i], self.chunks[i]['chunk_id']))
        if not graph:
            chosen = ranked[:top_k]
            return [dict(self.chunks[i], score=scores[i], retrieval_path=['vector']) for i in chosen]
        # Two best seed chunks + a bounded, deterministic 1-hop source/entity expansion.
        seeds = ranked[:max(1, min(2, top_k))]
        paths = {i: ['vector_seed'] for i in seeds}
        expanded = set(seeds)
        for seed in seeds:
            c = self.chunks[seed]
            neighbors = set(self.data['source_members'][c['source_id']])
            for entity in c.get('entity_ids', []):
                neighbors.update(self.data['entity_members'].get(entity, []))
            ordered = sorted((i for i in neighbors if allowed(i)),
                             key=lambda i: (-scores.get(i, 0), self.chunks[i]['chunk_id']))[:max_neighbors]
            for i in ordered:
                expanded.add(i)
                paths.setdefault(i, [self.chunks[seed]['chunk_id'], 'source_or_entity_edge'])
        candidates = sorted(expanded, key=lambda i: (i not in seeds, -scores.get(i, 0), self.chunks[i]['chunk_id']))[:top_k]
        return [dict(self.chunks[i], score=scores.get(i, 0), retrieval_path=paths[i]) for i in candidates]


def pack_context(chunks, max_chars=10000):
    """Fit whole evidence spans. Never silently truncate an individual citation."""
    packed, used = [], 0
    for c in chunks:
        item = {k: c[k] for k in ('chunk_id', 'source_id', 'start', 'end', 'text')}
        size = len(c['text'])
        if used + size <= max_chars:
            packed.append(item)
            used += size
    return packed
