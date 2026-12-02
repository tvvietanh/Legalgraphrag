"""Managed local BGE-M3 index/dev40 run, or offline finalization of saved results."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / 'src'))
from vnlegal.file_lock import acquire, release
from vnlegal.onnx_embedding import OnnxBgeEmbedding
from vnlegal.rag.experiment import run
from vnlegal.rag.index import build_index, Retriever
from vnlegal.rag.storage import read_json, write_json
from vnlegal.semantic_dev import (BENCHMARK, CACHE, CORPUS, INDEX,
                                 MODEL_DIRECTORY, OUTPUT, finalize)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['run', 'status', 'stop', 'finalize'])
    parser.add_argument('--workspace', type=Path, required=True)
    args = parser.parse_args()
    root = args.workspace.resolve()
    output = root / OUTPUT
    output.mkdir(parents=True, exist_ok=True)
    state_path, lock_path, stop = (output / name for name in
                                 ('driver-state.json', 'driver.lock', 'stop-requested.json'))

    if args.action == 'status':
        state = read_json(state_path) if state_path.exists() else {'status': 'not_started'}
        with lock_path.open('a') as lock:
            try:
                acquire(lock)
            except BlockingIOError:
                state['driver_active'] = True
            else:
                release(lock)
                state['driver_active'] = False
        if (root / CACHE / 'progress.json').exists():
            state['embedding_progress'] = read_json(root / CACHE / 'progress.json')
        print(json.dumps(state, indent=2))
        return 0
    if args.action == 'stop':
        write_json(stop, dict(reason='operator_requested', requested_at=datetime.now(timezone.utc).isoformat()))
        print('Stop requested; completed embeddings/results are retained.')
        return 0

    with lock_path.open('a') as lock:
        try:
            acquire(lock)
        except BlockingIOError:
            print('Semantic driver is already active.')
            return 2
        state = read_json(state_path) if state_path.exists() else {}

        def save(status, **details):
            state.update(status=status, updated_at=datetime.now(timezone.utc).isoformat(), **details)
            write_json(state_path, state)

        try:
            if args.action == 'finalize':
                result = finalize(root, CODE)
            else:
                if stop.exists():
                    stop.rename(output / ('resumed-stop-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json'))
                state = dict(status='starting', pid=os.getpid(), corpus=CORPUS, index=INDEX,
                             generation_api_calls=0, started_at=datetime.now(timezone.utc).isoformat())
                model = OnnxBgeEmbedding(root / MODEL_DIRECTORY, root / CACHE,
                                         threads=4, batch_size=1, workers=4)
                model.stop_file = stop
                save('encoding_corpus', model_id=model.model_id, model_revision=model.revision,
                     inference=model.inference_config)
                index = root / INDEX
                if index.exists() and not (index / 'manifest.json').exists():
                    index.rename(index.with_name(index.name + '-interrupted-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')))
                started = time.monotonic()
                if not index.exists():
                    build_index(root / CORPUS, index, embedding=model)
                save('loading_dense_index', index_build_seconds=time.monotonic() - started)
                if stop.exists():
                    raise InterruptedError('Operator stopped')
                retriever = Retriever(root / CORPUS, index, embedding=model)
                save('running_dev40', corpus_snapshot=retriever.manifest['snapshot_id'], chunks=len(retriever.chunks))
                report = run(retriever, root / BENCHMARK, output, embedding=model, split='dev',
                             variants=('vector', 'naive-graph'), mode='retrieval', top_k=5,
                             max_context_chars=10000, stop_file=stop)
                if report.get('stop_reason'):
                    raise InterruptedError('Experiment stopped')
                result = finalize(root, CODE, observations=dict(
                    query_inferences_this_process=model.query_inferences,
                    maximum_input_tokens_seen=model.max_tokens_seen,
                    note='Run-process observations only; may reuse historical results and cached corpus embeddings.'))
            print(json.dumps(result), flush=True)
            return 0
        except (KeyboardInterrupt, InterruptedError):
            save('operator_stopped')
            print('Stopped; cache/checkpoints preserved.')
            return 2
        except Exception as exc:
            save('failed', error_type=type(exc).__name__)
            print('Semantic driver failed: ' + type(exc).__name__ + '; artifacts preserved.')
            return 2
        finally:
            release(lock)


if __name__ == '__main__':
    raise SystemExit(main())
