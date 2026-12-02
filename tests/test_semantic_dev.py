"""Offline report recovery using synthetic corpus, model assets and dev results."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / 'src'))
from vnlegal.onnx_embedding import COMMIT, FILES, MODEL, REPO, OnnxBgeEmbedding, git_blob_digest
from vnlegal.rag.corpus import build_corpus
from vnlegal.rag.experiment import run, run_lock
from vnlegal.rag.index import build_index, Retriever
from vnlegal.rag.storage import digest, file_digest, read_json, write_json, write_rows
from vnlegal.semantic_dev import (BASELINE, BENCHMARK, CACHE, CORPUS, INDEX, INFERENCE,
                                 MODEL_DIRECTORY, OUTPUT, finalize, write_utf8)


class ReportWriterTests(unittest.TestCase):
    def test_utf8_report_under_cp1252_default(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'README.md'
            script = """
import locale,sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / 'src'))
from vnlegal.semantic_dev import write_utf8
text = '\\u0110\\u00e3 ho\\u00e0n t\\u1ea5t ki\\u1ec3m ch\\u1ee9ng'
write_utf8(Path(sys.argv[2]), text)
print(locale.getencoding())
"""
            env = dict(os.environ, PYTHONUTF8='0', PYTHONIOENCODING='cp1252')
            result = subprocess.run([sys.executable, '-c', script, str(CODE), str(target)],
                                    env=env, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            if os.name == 'nt':
                self.assertEqual(result.stdout.strip(), b'cp1252')
            self.assertEqual(target.read_text(encoding='utf-8'), '\u0110\u00e3 ho\u00e0n t\u1ea5t ki\u1ec3m ch\u1ee9ng')

    def test_failed_publish_retains_previous_complete_report(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'README.md'
            target.write_bytes(b'previous complete report')
            with patch('vnlegal.semantic_dev.os.replace', side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    write_utf8(target, 'replacement')
            self.assertEqual(target.read_bytes(), b'previous complete report')
            self.assertEqual(list(Path(folder).iterdir()), [target])


class FinalizeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / OUTPUT
        self.output.mkdir(parents=True)
        directory = self.root / MODEL_DIRECTORY
        directory.mkdir(parents=True)
        siblings = []
        for name in FILES:
            path = directory / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'synthetic public asset')
            siblings.append(dict(rfilename=name, size=path.stat().st_size, blobId=git_blob_digest(path.read_bytes())))
        manifest = dict(repository=REPO, commit=COMMIT, model_file=MODEL, pooling='cls',
                        normalize=True, prefix=None, max_tokens=8192, dimension=1024,
                        files={name: file_digest(directory / name) for name in FILES})
        write_json(directory / 'manifest.json', manifest)
        write_json(self.root / 'data/receipts/Xenova-bge-m3-public-model-metadata.json',
                   dict(sha=COMMIT, siblings=siblings))
        revision = digest(dict(assets={k: manifest[k] for k in
            ['repository', 'commit', 'files', 'pooling', 'normalize', 'prefix', 'max_tokens', 'dimension']},
            inference=INFERENCE))
        self.state = dict(status='failed', error_type='UnicodeEncodeError', pid=123,
                          started_at='2026-12-01T16:00:00+00:00', updated_at='2026-12-01T17:00:00+00:00',
                          model_id='Xenova/bge-m3/onnx-int8', model_revision=revision, inference=INFERENCE)
        write_json(self.output / 'driver-state.json', self.state)
        self.original_state = (self.output / 'driver-state.json').read_bytes()
        self.model = OnnxBgeEmbedding.__new__(OnnxBgeEmbedding)
        self.model.cache = self.root / CACHE
        self.model.cache.mkdir(parents=True)
        self.model.revision = revision
        self.model.batch_size = 1
        self.model.workers = 1
        self.model.cache_hits = 0
        self.model._infer = lambda texts: [[1.] + [0.] * 1023 for _ in texts]
        self.model.embed_query = lambda text: [1.] + [0.] * 1023
        build_corpus([dict(source_id='law:alpha', kind='law', document_id='book',
                           text='Synthetic law alpha. ' * 30, verified=False)], self.root / CORPUS, size=100, overlap=20)
        benchmark = self.root / BENCHMARK
        benchmark.mkdir(parents=True)
        queries = [dict(query_id=f'fixture:q{i}', question='alpha', gold_answers=['alpha'],
                        gold_source_ids=['law:alpha'] if i < 24 else ['document:book'],
                        qrel_level='article' if i < 24 else 'document') for i in range(40)]
        write_rows(benchmark / 'dev.jsonl', queries)
        bm = dict(schema_version='vnlegal.benchmark.v1', files={'dev.jsonl': file_digest(benchmark / 'dev.jsonl')})
        bm['benchmark_id'] = digest(bm)
        write_json(benchmark / 'manifest.json', bm)
        with redirect_stdout(io.StringIO()):
            build_index(self.root / CORPUS, self.root / INDEX, embedding=self.model)
            dense = Retriever(self.root / CORPUS, self.root / INDEX, embedding=self.model)
            run(dense, benchmark, self.output, split='dev', variants=('vector', 'naive-graph'))
            lexical_index = self.root / 'lexical'
            build_index(self.root / CORPUS, lexical_index)
            lexical = Retriever(self.root / CORPUS, lexical_index)
            run(lexical, benchmark, self.root / BASELINE, split='dev', variants=('vector', 'naive-graph'))

    def result_files(self):
        return sorted((self.output / 'results').glob('*.json'))

    def test_finalize_without_inference_preserves_inputs_and_can_repeat(self):
        protected = self.result_files() + list((self.root / INDEX).glob('*.json'))
        active = self.root / 'data/kb/labor-a-semantic-index.active.json'
        active.write_bytes(b'previous active pointer')
        protected.append(active)
        before = {p: p.read_bytes() for p in protected}
        with patch.object(OnnxBgeEmbedding, '__init__', side_effect=AssertionError('no inference')):
            result = finalize(self.root, CODE)
            finalize(self.root, CODE)
        self.assertEqual(result['records'], 80)
        self.assertEqual(result['inference_calls'], 0)
        self.assertEqual(before, {p: p.read_bytes() for p in protected})
        self.assertEqual((self.output / 'finalization-input-state.json').read_bytes(), self.original_state)
        state = read_json(self.output / 'driver-state.json')
        self.assertEqual(state['status'], 'completed')
        self.assertEqual(state['pid'], 123)
        self.assertNotIn('error_type', state)
        provenance = read_json(self.output / 'embedding-provenance.json')
        self.assertIsNone(provenance['maximum_input_tokens_seen'])
        self.assertIsNone(provenance['input_truncations'])
        run_provenance = read_json(self.output / 'run-provenance.json')
        self.assertIsNone(run_provenance['measurement']['source_code_sha256'])
        comparison = read_json(self.output / 'tfidf-vs-bge-comparison.json')
        self.assertFalse(comparison['latency_comparable_across_backends'])
        self.assertEqual(active.read_bytes(), b'previous active pointer')
        receipt = read_json(self.output / 'finalization-receipt.json')
        for name, checksum in receipt['protected_input_sha256'].items():
            self.assertEqual(file_digest(self.root / name), checksum)
        for name, checksum in receipt['output_sha256'].items():
            self.assertEqual(file_digest(self.output / name), checksum)

    def test_cli_finalize_uses_saved_results_without_loading_fake_onnx(self):
        env = dict(os.environ, PYTHONUTF8='0', PYTHONIOENCODING='cp1252')
        result = subprocess.run([sys.executable, str(CODE / 'scripts/run-semantic-dev.py'),
                                 'finalize', '--workspace', str(self.root)],
                                capture_output=True, env=env, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(read_json(self.output / 'driver-state.json')['status'], 'completed')
        self.assertTrue((self.output / 'README.md').read_text(encoding='utf-8'))

    def test_missing_or_duplicate_pair_cannot_finalize(self):
        path = self.result_files()[0]
        row = read_json(path)
        replacement = next(p for p in self.result_files()[1:] if read_json(p)['variant'] == row['variant'])
        write_json(replacement, row)
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            finalize(self.root, CODE)
        self.assertFalse((self.output / 'README.md').exists())

    def test_metric_tamper_cannot_finalize(self):
        path = self.result_files()[0]
        row = read_json(path)
        row['metrics'][next(iter(row['metrics']))] = -1
        write_json(path, row)
        with self.assertRaisesRegex(ValueError, 'metric'):
            finalize(self.root, CODE)

    def test_missing_query_variant_cannot_finalize(self):
        self.result_files()[0].rename(self.output / 'incomplete-result.saved')
        with self.assertRaisesRegex(ValueError, 'Incomplete dev40'):
            finalize(self.root, CODE)
        self.assertEqual(read_json(self.output / 'driver-state.json'), self.state)

    def test_source_span_tamper_cannot_finalize(self):
        path = self.result_files()[0]
        row = read_json(path)
        row['context'][0]['text'] = 'fabricated'
        write_json(path, row)
        with self.assertRaisesRegex(ValueError, 'corpus chunk'):
            finalize(self.root, CODE)

    def test_corrupt_index_cannot_finalize(self):
        with (self.root / INDEX / 'index.json').open('ab') as stream:
            stream.write(b' ')
        with self.assertRaisesRegex(ValueError, 'index file'):
            finalize(self.root, CODE)

    def test_invalid_cache_is_preserved_and_rejected(self):
        cache_file = next((self.root / CACHE).glob('*.json'))
        cached = read_json(cache_file)
        cached['vector'] = [0.] * 1024
        write_json(cache_file, cached)
        before = cache_file.read_bytes()
        with self.assertRaisesRegex(ValueError, 'embedding cache'):
            finalize(self.root, CODE)
        self.assertEqual(cache_file.read_bytes(), before)

    def test_does_not_finalize_while_retrieval_lock_is_held(self):
        with run_lock(self.output):
            with self.assertRaisesRegex(ValueError, 'already running'):
                finalize(self.root, CODE)


if __name__ == '__main__':
    unittest.main()
