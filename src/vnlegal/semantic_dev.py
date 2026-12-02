"""Validate and finish the fixed dense dev pilot without inference or downloads."""
from datetime import datetime, timezone
from hashlib import sha256
import math
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace

from .onnx_embedding import COMMIT, FILES, MODEL, REPO, git_blob_digest
from .rag.benchmark import normalized
from .rag.experiment import plan, run_lock
from .rag.index import Retriever, unit
from .rag.metrics import report as aggregate
from .rag.storage import digest, file_digest, read_json, write_json


OUTPUT = 'data/runs/labor-a-retrieval-dev40-bge-m3-int8-v001'
CORPUS = 'data/kb/labor-a-common-corpus-20261201-v002/corpus'
INDEX = 'data/kb/labor-a-bge-m3-int8-index-v001'
BENCHMARK = 'data/benchmarks/vilegalexperts-200-v001/prepared-v002'
BASELINE = 'data/runs/labor-a-retrieval-dev40-tfidf-v002'
CACHE = 'data/embeddings/bge-m3-int8-corpus-v002'
MODEL_DIRECTORY = 'data/models/bge-m3-xenova-int8-4de132583038'
INFERENCE = dict(runtime='onnxruntime', runtime_version='1.20.1', provider='CPUExecutionProvider',
                 threads=4, batch_size=1, document_workers=4, query_batch_size=1)


def write_utf8(path, text):
    """Publish a complete UTF-8 report; Windows readers never reopen a live temp file."""
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8',
                                         newline='\n', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _model_identity(root, state):
    directory = root / MODEL_DIRECTORY
    manifest = read_json(directory / 'manifest.json')
    metadata = read_json(root / 'data/receipts/Xenova-bge-m3-public-model-metadata.json')
    expected = dict(repository=REPO, commit=COMMIT, model_file=MODEL, pooling='cls',
                    normalize=True, prefix=None, max_tokens=8192, dimension=1024)
    if any(manifest.get(k) != v for k, v in expected.items()) or metadata['sha'] != COMMIT:
        raise ValueError('Changed pinned model configuration')
    inventory = {row['rfilename']: row for row in metadata['siblings']}
    if set(manifest['files']) != set(FILES):
        raise ValueError('Changed model asset list')
    for name, checksum in manifest['files'].items():
        path, info = directory / name, inventory[name]
        if file_digest(path) != checksum or path.stat().st_size != info['size']:
            raise ValueError('Changed pinned model asset')
        upstream = info.get('lfs', {}).get('sha256')
        if (checksum != upstream if upstream else git_blob_digest(path.read_bytes()) != info['blobId']):
            raise ValueError('Model asset differs from public metadata')
    if state.get('inference') != INFERENCE:
        raise ValueError('Changed inference configuration')
    revision = digest(dict(assets={k: manifest[k] for k in
        ['repository', 'commit', 'files', 'pooling', 'normalize', 'prefix', 'max_tokens', 'dimension']},
        inference=INFERENCE))
    if state.get('model_revision') != revision or state.get('model_id') != 'Xenova/bge-m3/onnx-int8':
        raise ValueError('Changed model runtime revision')
    return SimpleNamespace(model_id=state['model_id'], revision=revision), manifest


def _validate_records(output, manifest, questions, retriever):
    expected = {(q['query_id'], v) for q in questions for v in ('vector', 'naive-graph')}
    records, seen, spans = [], set(), 0
    by_query = {q['query_id']: q for q in questions}
    for path in sorted((output / 'results').glob('*.json')):
        row = read_json(path)
        pair = row['query_id'], row['variant']
        key = digest([manifest['experiment_id'], row['variant'], row['query_id']])
        if pair not in expected or pair in seen or path.name != key + '.json':
            raise ValueError('Unexpected or duplicate dev record')
        seen.add(pair)
        if (row.get('experiment_id') != manifest['experiment_id'] or row['status'] != 'retrieval_only'
                or row.get('model_calls') != 0 or row.get('billed_tokens') != 0):
            raise ValueError('Incomplete or unauthorized dev record')
        q = by_query[row['query_id']]
        contexts = row['context']
        if (len(contexts) > manifest['top_k'] or
                sum(len(c['text']) for c in contexts) > manifest['max_context_chars'] or
                row['retrieved_chunk_ids'] != [c['chunk_id'] for c in contexts] or
                row['retrieved_source_ids'] != list(dict.fromkeys(c['source_id'] for c in contexts))):
            raise ValueError('Context/ranking contract mismatch')
        for c in contexts:
            original = retriever.chunk_by_id[c['chunk_id']]
            if any(c[k] != original[k] for k in ('source_id', 'start', 'end', 'text')):
                raise ValueError('Context differs from corpus chunk')
            if retriever.sources[c['source_id']]['text'][c['start']:c['end']] != c['text']:
                raise ValueError('Retrieval evidence mismatch')
            spans += 1
        ranked = []
        for sid in row['retrieved_source_ids']:
            document = retriever.sources[sid].get('document_id')
            canonical = 'document:' + normalized(document) if q['qrel_level'] == 'document' and document else sid
            if canonical not in ranked:
                ranked.append(canonical)
        gold = set(q['gold_source_ids'])
        scores = {f'recall@{k}': len(set(ranked[:k]) & gold) / len(gold) for k in (1, 3, 5)}
        scores['mrr'] = next((1 / (i + 1) for i, sid in enumerate(ranked) if sid in gold), 0)
        ideal = sum(1 / math.log2(i + 2) for i in range(min(5, len(gold))))
        scores['ndcg@5'] = sum(1 / math.log2(i + 2) for i, sid in enumerate(ranked[:5]) if sid in gold) / ideal
        scores = {q['qrel_level'] + '_' + name: value for name, value in scores.items()}
        if set(scores) != set(row['metrics']) or any(
                not math.isclose(row['metrics'][name], value, rel_tol=0, abs_tol=1e-12)
                for name, value in scores.items()):
            raise ValueError('Independent metric verification failed')
        records.append(row)
    if len(questions) != 40 or seen != expected:
        raise ValueError('Incomplete dev40 run')
    summary = read_json(output / 'report.json')
    if (aggregate(records)['systems'] != summary['systems'] or summary.get('status') != 'finished'
            or summary.get('expected_rows') != 80 or summary.get('stop_reason')
            or summary.get('experiment_id') != manifest['experiment_id']):
        raise ValueError('Report differs from saved records')
    return records, spans, summary


def _cache_coverage(root, retriever, model):
    checked = {}
    for chunk, vector in zip(retriever.chunks, retriever.data['vectors']):
        text = chunk['text']
        if text not in checked:
            path = root / CACHE / (digest([model.model_id, model.revision, text]) + '.json')
            cached = read_json(path)
            values = cached['vector']
            if (cached.get('model_id') != model.model_id or cached.get('revision') != model.revision
                    or cached.get('text_sha256') != sha256(text.encode('utf-8')).hexdigest()
                    or len(values) != 1024 or not all(type(v) in (float, int) and math.isfinite(v) for v in values)
                    or not math.isclose(sum(v * v for v in values), 1, abs_tol=1e-4)):
                raise ValueError('Invalid corpus embedding cache')
            checked[text] = unit(values)
        if len(vector) != 1024 or any(not math.isclose(a, b, rel_tol=0, abs_tol=1e-12)
                                      for a, b in zip(vector, checked[text])):
            raise ValueError('Index vector differs from embedding cache')
    if len(retriever.data['vectors']) != len(retriever.chunks):
        raise ValueError('Index vector count differs from corpus')
    return dict(chunks=len(retriever.chunks), unique_texts=len(checked), valid_cached_chunks=len(retriever.chunks))


def _markdown(comparison):
    lines = ['# BGE-M3 INT8 so với TF-IDF trên 40 câu dev', '',
             'Đã hoàn tất 80 lượt truy xuất; không sinh đáp án hoặc gọi API trả phí.', '',
             '## Chất lượng truy xuất', '',
             'Tách riêng 24 câu điều luật và 16 câu văn bản; nhãn upstream chưa được duyệt pháp lý.', '',
             '| Backend / phương án | Article Recall@1 / @3 / @5 | Article MRR / nDCG@5 | Document Recall@1 / @3 / @5 | Document MRR / nDCG@5 |',
             '|---|---|---|---|---|']
    for backend, key in [('TF-IDF', 'tfidf'), ('BGE-M3 INT8', 'bge_m3_int8')]:
        for variant in ('vector', 'naive-graph'):
            metrics = comparison[key][variant]['metrics']
            cells = []
            for level in ('article', 'document'):
                cells.append(' / '.join(f'{metrics[level + "_recall@" + str(k)]["mean"]:.2%}' for k in (1, 3, 5)))
                cells.append(' / '.join(f'{metrics[level + "_" + name]["mean"]:.4f}' for name in ('mrr', 'ndcg@5')))
            lines.append(f'| {backend} / {variant} | ' + ' | '.join(cells) + ' |')
    lines += ['', '## Độ trễ đã ghi nhận', '',
              'TF-IDF được đo trên máy cũ, BGE trên máy Windows hiện tại. Không so tốc độ trực tiếp giữa hai máy.', '',
              '| Backend / phương án | Median ms | p95 ms |', '|---|---:|---:|']
    for backend, key in [('TF-IDF (máy cũ)', 'tfidf'), ('BGE-M3 INT8 (Windows)', 'bge_m3_int8')]:
        for variant in ('vector', 'naive-graph'):
            latency = comparison[key][variant]['seconds']
            lines.append(f'| {backend} / {variant} | {1000 * latency["median"]:.2f} | {1000 * latency["p95"]:.2f} |')
    lines += ['', '## Giới hạn', '',
              '- Đây là pilot 40 dev với bản Xenova ONNX INT8, không phải FP32 BAAI; chưa chạy 200 test.',
              '- Kết quả chỉ mô tả mẫu 40 dev; không suy diễn ý nghĩa thống kê hoặc khái quát sang 200 test.',
              '- Vector dùng cosine; naive graph dùng seed dense và mở rộng 1-hop theo nguồn/entity.',
              '- Fact/Rule/Ontology và agents chưa được đánh giá ở đây; vẫn candidate và chưa verified.',
              '- Lượt finalize chỉ kiểm tra artifact và xuất báo cáo, không chạy lại embedding hoặc retrieval.',
              '- Số inference và maximum token quan sát ở lượt chạy cũ chưa có provenance đầy đủ; ghi null thay vì suy đoán.', '',
              'Chi tiết: report.json, validation.json, tfidf-vs-bge-comparison.json, embedding-provenance.json,',
              'run-provenance.json và finalization-receipt.json.']
    return '\n'.join(lines) + '\n'


def finalize(root, code_root, *, observations=None):
    """Caller must hold driver.lock. No embedding provider is constructed here."""
    root, code_root = Path(root).resolve(), Path(code_root).resolve()
    output = root / OUTPUT
    with run_lock(output):
        state = read_json(output / 'driver-state.json')
        model, _ = _model_identity(root, state)
        retriever = Retriever(root / CORPUS, root / INDEX, embedding=model)
        receipt = read_json(root / INDEX / 'manifest.json')
        if (receipt['naive_graph_sha256'] != file_digest(root / INDEX / 'naive-graph.json')
                or receipt['chunks'] != len(retriever.chunks) or receipt['backend'] != 'dense'
                or receipt['model_id'] != model.model_id or receipt['revision'] != model.revision
                or receipt['index_id'] != retriever.data['index_id']
                or receipt['corpus_snapshot'] != retriever.manifest['snapshot_id']):
            raise ValueError('Changed dense index manifest')
        manifest, questions = plan(retriever, root / BENCHMARK, split='dev',
            variants=('vector', 'naive-graph'), mode='retrieval', top_k=5, max_context_chars=10000)
        if read_json(output / 'manifest.json') != manifest:
            raise ValueError('Saved experiment protocol differs')
        baseline = root / BASELINE
        bm = read_json(baseline / 'manifest.json')
        for key in ('corpus_snapshot', 'benchmark_id', 'split', 'top_k', 'max_context_chars', 'retrieval_metrics_version'):
            if bm[key] != manifest[key]:
                raise ValueError('Baseline and dense protocols differ')
        if (bm.get('backend') != 'tfidf' or bm.get('model') is not None
                or bm.get('variants') != ['vector', 'naive-graph']
                or digest({k: v for k, v in bm.items() if k != 'experiment_id'}) != bm['experiment_id']):
            raise ValueError('Changed baseline experiment manifest')
        _, spans, summary = _validate_records(output, manifest, questions, retriever)
        _validate_records(baseline, bm, questions, retriever)
        if (sum(q['qrel_level'] == 'article' for q in questions) != 24
                or sum(q['qrel_level'] == 'document' for q in questions) != 16):
            raise ValueError('Changed dev40 qrel groups')
        coverage = _cache_coverage(root, retriever, model)
        prior = read_json(baseline / 'report.json')
        inputs = [root / INDEX / name for name in ('index.json', 'manifest.json', 'naive-graph.json')]
        inputs += [output / 'manifest.json', output / 'report.json', root / BENCHMARK / 'dev.jsonl',
                   root / BENCHMARK / 'manifest.json', baseline / 'manifest.json', baseline / 'report.json',
                   root / MODEL_DIRECTORY / 'manifest.json']
        inputs += list((output / 'results').glob('*.json'))
        inputs += list((baseline / 'results').glob('*.json'))
        inputs += list((root / CACHE).glob('*.json'))
        inputs += [root / MODEL_DIRECTORY / name for name in FILES]
        inputs += [root / 'data/receipts/Xenova-bge-m3-public-model-metadata.json']
        inputs += [root / CORPUS / name for name in ('manifest.json', 'documents.jsonl', 'chunks.jsonl')]
        protected = {p.relative_to(root).as_posix(): file_digest(p) for p in inputs}
        now = datetime.now(timezone.utc).isoformat()
        history = output / 'finalization-input-state.json'
        if not history.exists():
            with history.open('xb') as stream:
                stream.write((output / 'driver-state.json').read_bytes())
        original = read_json(history)
        validation = dict(records=80, queries=40, independent_metrics_match=True,
                          verified_context_spans=spans, generation_api_calls=0,
                          protocol_matches_tfidf_baseline=True, **coverage)
        previous_validation = read_json(output / 'validation.json') if (output / 'validation.json').exists() else {}
        validation['no_input_truncation'] = previous_validation.get('no_input_truncation')
        validation['truncation_evidence'] = 'Prior validation claim; historical maximum token observation is unavailable.'
        comparison = dict(corpus_snapshot=manifest['corpus_snapshot'], questions=40, generation_api_calls=0,
            dense_model=dict(model_id=model.model_id, revision=model.revision,
                             conversion='Xenova ONNX INT8', pooling='cls', normalized=True),
            tfidf=prior['systems'], bge_m3_int8=summary['systems'],
            latency_comparable_across_backends=False,
            limitations=['40-dev pilot only; no 200-test evaluation or legal label approval.',
                         'INT8 conversion is not FP32 BAAI weights; article/document qrels remain separate.',
                         'TF-IDF timings came from the old machine; BGE timings came from Windows.',
                         'No reranking, generation, project graph or agent evaluation.',
                         'Saved retrieval timings are preserved; finalization does not rerun inference.'])
        write_json(output / 'validation.json', validation)
        write_json(output / 'tfidf-vs-bge-comparison.json', comparison)
        write_utf8(output / 'README.md', _markdown(comparison))
        write_json(output / 'embedding-provenance.json', dict(
            model_manifest_sha256=file_digest(root / MODEL_DIRECTORY / 'manifest.json'),
            model_id=model.model_id, model_revision=model.revision, inference_config=INFERENCE,
            maximum_input_tokens_seen=None, input_truncations=None,
            query_inferences_this_process=observations['query_inferences_this_process'] if observations else 0,
            generation_api_calls=0, cache_coverage=coverage,
            historical_observations='Unknown: measurement process stopped before provenance was saved.',
            current_run_observations=observations, phase='artifact_finalization'))
        code = ['scripts/run-semantic-dev.py', 'src/vnlegal/semantic_dev.py', 'src/vnlegal/file_lock.py',
                'src/vnlegal/onnx_embedding.py', 'src/vnlegal/rag/index.py', 'src/vnlegal/rag/experiment.py']
        write_json(output / 'run-provenance.json', dict(
            measurement=dict(driver_state='finalization-input-state.json', started_at=original.get('started_at'),
                             last_updated_at=original.get('updated_at'), source_code_sha256=None,
                             note='Historical code hashes and inference counters were not saved; do not infer them from current code.'),
            finalization=dict(at=now, pid=os.getpid(), inference_calls=0, generation_api_calls=0,
                              source_code_sha256={name: file_digest(code_root / name) for name in code}),
            benchmark_dev_sha256=file_digest(root / BENCHMARK / 'dev.jsonl'),
            index_manifest_sha256=file_digest(root / INDEX / 'manifest.json'),
            tfidf_baseline_manifest_sha256=file_digest(baseline / 'manifest.json'),
            protected_input_sha256=protected))
        if any(file_digest(root / name) != checksum for name, checksum in protected.items()):
            raise ValueError('Inputs changed during finalization')
        outputs = ['README.md', 'validation.json', 'tfidf-vs-bge-comparison.json',
                   'embedding-provenance.json', 'run-provenance.json', 'finalization-input-state.json']
        write_json(output / 'finalization-receipt.json', dict(
            schema_version='vnlegal.semantic-dev-finalization.v1', finalized_at=now,
            records=80, queries=40, verified_context_spans=spans, **coverage,
            protected_inputs_unchanged=True, protected_input_sha256=protected,
            output_sha256={name: file_digest(output / name) for name in outputs},
            inference_calls=0, generation_api_calls=0, test200_started=False,
            active_pointer_changed=False, production_ready=False))
        state.pop('error_type', None)
        state.update(status='completed', updated_at=now, rows=80, finalization_only=observations is None,
                     index_manifest_sha256=file_digest(root / INDEX / 'manifest.json'),
                     finalization_receipt='finalization-receipt.json')
        write_json(output / 'driver-state.json', state)
        return dict(status='completed', report=str(output / 'README.md'), records=80,
                    verified_context_spans=spans, inference_calls=0, generation_api_calls=0)
