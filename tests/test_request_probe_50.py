"""Real probe loop/ledger with synthetic files; no network or credentials."""
import argparse
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('request_probe_50', ROOT / 'scripts/run-request-probe-50.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class FakeClient:
    model_id = 'fixture'
    revision = None
    is_test_double = True
    calls = 0
    outcomes = []

    def __init__(self, model, **kwargs):
        self.max_output_tokens = kwargs['max_output_tokens']
        self.usage = []; self.response_metadata = []; self.transport_metadata = {}
        self.calls_started = 0
        self.last_response_envelope = self.last_response_content = self.last_http_error = self.last_failure = None

    def generate_raw(self, role, content, output_format):
        FakeClient.calls += 1; self.calls_started += 1
        kind = FakeClient.outcomes.pop(0) if FakeClient.outcomes else 'ok'
        self.transport_metadata = {'wire_format': 'sse', 'headers_seconds': .01}
        if kind == 'error':
            self.last_failure = {'category': 'http_service', 'http_status': 502, 'phase': 'opening'}
            self.last_http_error = {'status': 502, 'body_redacted': 'fixture'}
            raise probe.RemoteModelError('Remote generation rejected: HTTP_502')
        if kind == 'partial':
            self.stream_observer('data: fixture\n', '{')
            self.last_response_envelope = 'data: fixture\n'; self.last_response_content = '{'
            self.last_failure = {'category': 'timeout', 'phase': 'reading_stream'}
            raise probe.RemoteModelError('Remote generation rejected: TimeoutError')
        raw = 'broken json' if kind == 'invalid' else json.dumps({'fixture': True, 'quality_fail': kind == 'quality'})
        self.stream_observer('data: fixture\n', '')
        self.stream_observer('data: fixture\n\n', raw)
        self.last_response_envelope = 'data: fixture\n\n'; self.last_response_content = raw
        self.usage.append({'prompt_tokens': 1, 'completion_tokens': 1, 'total_tokens': 2})
        self.response_metadata.append({'finish_reason': 'length' if kind == 'length' else 'stop'})
        return raw


def fixture_quality(value, *args):
    return {'status': 'validation_failed' if value.get('quality_fail') else 'technical_pass',
            'flags': [], 'verified': False}


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT); self.addCleanup(self.tmp.cleanup)
        self.workspace = Path(self.tmp.name)
        self.source = self.workspace / 'data/runs/kb-extraction-500-v001'; self.source.mkdir(parents=True)
        self.out = self.workspace / 'data/runs/request-probe-50-v001'
        self.write(self.workspace / 'source-map.json', {'bundle': {}})
        (self.workspace / 'source.txt').write_text('synthetic')
        entries = []
        for i in range(500):
            entry = {'case_id': f'fixture:{i}', 'status': 'input_blocked'}
            if i < 80:
                path = self.workspace / f'request-{i}.json'
                self.write(path, {'role': 'fixture', 'content': f'synthetic case {i}'})
                entry.update(status='ready', request=path.name, request_sha256=probe.sha256(path),
                    source_map_sha256=probe.sha256(self.workspace / 'source-map.json'),
                    source={'uri': 'source.txt', 'sha256': probe.sha256(self.workspace / 'source.txt')})
            entries.append(entry)
        self.entries = entries
        (self.source / 'selection.jsonl').write_text('\n'.join(map(json.dumps, entries)))
        self.write(self.source / 'manifest.json', {'model': 'fixture', 'ledger': 'ledger.sqlite3',
            'selection_sha256': probe.sha256(self.source / 'selection.jsonl')})
        self.write(self.source / 'summary.json', {'rows': []})
        self.write(self.source / 'checkpoint.json', {'status': 'fixture_unchanged'})
        self.source_hashes = {name: probe.sha256(self.source / name) for name in ['summary.json', 'checkpoint.json']}
        self.ledger = probe.TokenLedger(self.workspace / 'ledger.sqlite3')
        FakeClient.calls = 0; FakeClient.outcomes = []

    def write(self, path, value):
        path.write_text(json.dumps(value))

    def args(self, **kwargs):
        return argparse.Namespace(workspace=self.workspace, output_dir=kwargs.get('output_dir', 'data/runs/request-probe-50-v001'),
            target_responses=kwargs.get('target', 50), delay_seconds=kwargs.get('delay', 0), timeout=300,
            target_cases=kwargs.get('cases'), seed_probe=kwargs.get('seed'),
            max_accounted_tokens=kwargs.get('budget', 1500000), run=kwargs.get('run', True), status=False)

    def run_probe(self, **kwargs):
        with patch.object(probe, 'configured_credentials', return_value=contextlib.nullcontext()) as credentials, \
             patch.object(probe, 'OpenAICompatibleJsonModel', FakeClient), \
             patch.object(probe, 'quality', side_effect=fixture_quality), \
             patch.object(probe.time, 'sleep') as sleep, contextlib.redirect_stdout(io.StringIO()):
            code = probe.execute(self.args(**kwargs))
        return code, credentials.call_count, sleep.call_count

    def summary(self):
        return probe.read(self.out / 'summary.json')

    def test_keeps_going_until_fifty_responses_including_bad_quality(self):
        FakeClient.outcomes = ['error', 'partial', 'quality', 'invalid', 'length'] + ['quality'] * 49
        code, _, _ = self.run_probe()
        summary = self.summary()
        self.assertEqual(code, 0)
        self.assertEqual(FakeClient.calls, 52)
        self.assertEqual(summary['responses_received'], 50)
        self.assertEqual(summary['post_attempts'], 52)
        self.assertEqual(summary['counts']['request_uncertain'], 2)
        self.assertEqual(summary['counts']['validation_failed'], 48)
        self.assertEqual(summary['counts']['incomplete_output'], 1)
        self.assertEqual(summary['counts']['parse_or_validation_error'], 1)
        self.assertEqual(len({r['request_id'] for r in summary['rows']}), 52)
        self.assertEqual(self.ledger.status()['requests'], {'succeeded': 50, 'uncertain': 2})
        for name, digest in self.source_hashes.items():
            self.assertEqual(probe.sha256(self.source / name), digest)
        partial = summary['rows'][1]
        self.assertTrue((self.out / 'responses' / partial['request_id'] / 'raw-content.txt').exists())
        self.assertTrue((self.out / 'error-batch.json').exists())

    def test_completed_resume_sends_nothing(self):
        self.run_probe(target=2)
        code, credentials, _ = self.run_probe(target=2)
        self.assertEqual((code, FakeClient.calls, credentials), (0, 2, 0))

    def test_prior_cohort_and_shared_ledger_requests_are_skipped(self):
        self.write(self.source / 'summary.json', {'rows': [{'case_id': 'fixture:0'}]})
        request = probe.read(self.workspace / 'request-1.json')
        identifier, _, reservation = probe.fingerprint('fixture', request)
        self.ledger.reserve(identifier, 'fixture', reservation); self.ledger.settle(identifier)
        self.run_probe(target=2)
        self.assertEqual([r['case_id'] for r in self.summary()['rows']], ['fixture:2', 'fixture:3'])

    def test_budget_blocks_before_paid_client(self):
        code, _, _ = self.run_probe(target=2, budget=1)
        self.assertEqual(code, 2); self.assertEqual(FakeClient.calls, 0)
        self.assertEqual(self.summary()['status'], 'budget_exhausted')
        self.assertEqual(self.summary()['rows'], [])
        self.assertEqual(self.ledger.status()['accounted_tokens'], 0)

    def test_no_available_input_is_reported_incomplete(self):
        self.write(self.source / 'summary.json', {'rows': [{'case_id': f'fixture:{i}'} for i in range(80)]})
        code, _, _ = self.run_probe(target=2)
        self.assertEqual(code, 2); self.assertEqual(FakeClient.calls, 0)
        self.assertEqual(self.summary()['status'], 'input_exhausted')

    def test_delay_between_requests_and_not_after_target(self):
        code, _, sleeps = self.run_probe(target=2, delay=2)
        self.assertEqual(code, 0); self.assertGreaterEqual(sleeps, 1)
        self.assertLessEqual(sleeps, 2)

    def test_interrupted_request_is_never_resent(self):
        self.out.mkdir(parents=True)
        request = probe.read(self.workspace / 'request-0.json')
        identifier, _, reservation = probe.fingerprint('fixture', request)
        folder = self.out / 'responses' / identifier; folder.mkdir(parents=True)
        self.ledger.reserve(identifier, 'fixture', reservation)
        args = self.args(target=2)
        manifest = probe.read(self.source / 'manifest.json')
        self.write(self.out / 'summary.json', {'configuration': probe.configuration(args, 'fixture', manifest['selection_sha256']),
            'rows': [{'case_id': 'fixture:0', 'request_id': identifier, 'status': 'requesting', 'post_attempted': True,
                      'response_received': False, 'started_at': probe.utc_now(), 'usage': []}]})
        code, _, _ = self.run_probe(target=2)
        self.assertEqual(code, 0); self.assertEqual(FakeClient.calls, 2)
        self.assertEqual(self.summary()['rows'][0]['status'], 'request_uncertain')
        self.assertEqual([r['case_id'] for r in self.summary()['rows'][1:]], ['fixture:1', 'fixture:2'])

    def test_offline_plan_never_loads_credentials_or_writes(self):
        code, credentials, _ = self.run_probe(run=False)
        self.assertEqual((code, credentials, FakeClient.calls), (0, 0, 0))
        self.assertFalse(self.out.exists())

    def test_source_lock_prevents_concurrent_probe(self):
        import fcntl
        with (self.source / 'runner.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                self.run_probe(target=2)
        self.assertEqual(FakeClient.calls, 0)

    def test_changed_configuration_is_rejected_before_more_requests(self):
        self.run_probe(target=2)
        with self.assertRaises(ValueError):
            self.run_probe(target=3)
        self.assertEqual(FakeClient.calls, 2)

    def test_stale_input_is_logged_and_skipped(self):
        (self.workspace / 'request-0.json').write_text('{}')
        code, _, _ = self.run_probe(target=2)
        self.assertEqual(code, 0); self.assertEqual(FakeClient.calls, 2)
        self.assertEqual(self.summary()['counts'], {'input_error': 1, 'technical_pass': 2})

    def test_stop_file_sends_nothing(self):
        self.out.mkdir(parents=True)
        self.write(self.out / 'stop-requested.json', {'reason': 'fixture'})
        code, _, _ = self.run_probe(target=2)
        self.assertEqual(code, 2); self.assertEqual(FakeClient.calls, 0)
        self.assertEqual(self.summary()['status'], 'operator_stopped')

    def test_status_does_not_require_repeating_nondefault_configuration(self):
        self.run_probe(target=2)
        args = self.args(target=50); args.run = False; args.status = True
        with contextlib.redirect_stdout(io.StringIO()), patch.object(probe, 'configured_credentials') as credentials:
            self.assertEqual(probe.execute(args), 0)
        credentials.assert_not_called()

    def test_snapshot_retries_readonly_busy_after_releasing_connection(self):
        import sqlite3
        from contextlib import closing
        pauses=[]
        with closing(sqlite3.connect(self.workspace/'ledger.sqlite3',isolation_level=None)) as blocker:
            blocker.execute('BEGIN EXCLUSIVE')
            def pause(seconds):pauses.append(seconds);blocker.rollback()
            limit,rows=probe.ledger_snapshot(self.workspace/'ledger.sqlite3',timeout_seconds=0,sleep=pause)
        self.assertEqual(limit,10000000);self.assertEqual(rows,{})
        self.assertEqual(pauses,[.2])

    def test_snapshot_does_not_retry_nonbusy_sqlite_error(self):
        import sqlite3
        exc=sqlite3.OperationalError('fixture');exc.sqlite_errorcode=sqlite3.SQLITE_CANTOPEN
        with patch.object(probe.sqlite3,'connect',side_effect=exc) as connect,patch.object(probe.time,'sleep') as sleep:
            with self.assertRaises(sqlite3.OperationalError):
                probe.ledger_snapshot(self.workspace/'ledger.sqlite3',sleep=sleep)
        self.assertEqual(connect.call_count,1);sleep.assert_not_called()

    def test_snapshot_closes_every_connection(self):
        import sqlite3
        original=sqlite3.connect;opened=[]
        def capture(*args,**kwargs):
            db=original(*args,**kwargs);opened.append(db);return db
        with patch.object(probe.sqlite3,'connect',side_effect=capture):probe.ledger_snapshot(self.workspace/'ledger.sqlite3')
        for db in opened:
            with self.assertRaises(sqlite3.ProgrammingError):db.execute('SELECT 1')

    def test_fixed_case_sample_keeps_seed_failures_and_never_resends(self):
        FakeClient.outcomes = ['error', 'quality', 'ok']
        self.run_probe(target=2)
        seed_hash = probe.sha256(self.out / 'summary.json')
        artifact_hashes = {str(p): probe.sha256(p) for p in self.out.rglob('*') if p.is_file()}
        new_dir = 'data/runs/request-probe-400-v001'
        FakeClient.outcomes = ['error', 'quality', 'error']
        code, _, _ = self.run_probe(cases=6, seed='data/runs/request-probe-50-v001', output_dir=new_dir)
        summary = probe.read(self.workspace / new_dir / 'summary.json')
        self.assertEqual(code, 0)
        self.assertEqual(summary['processed_cases'], 6)
        self.assertEqual(summary['responses_received'], 3)
        self.assertEqual(summary['counts'], {'request_uncertain': 3, 'validation_failed': 2, 'technical_pass': 1})
        self.assertEqual(summary['seed_provenance']['imported_cases'], 3)
        self.assertEqual(FakeClient.calls, 6)
        self.assertEqual(len({r['request_id'] for r in summary['rows']}), 6)
        self.assertEqual(probe.sha256(self.out / 'summary.json'), seed_hash)
        for path, digest in artifact_hashes.items():
            self.assertEqual(probe.sha256(Path(path)), digest)
        for row in summary['rows'][:3]:
            self.assertEqual(row['sample_origin'], 'seed_probe')
            self.assertTrue((self.workspace / row['artifact_dir'] / 'metadata.json').exists())
        code, credentials, _ = self.run_probe(cases=6, seed='data/runs/request-probe-50-v001', output_dir=new_dir)
        self.assertEqual((code, credentials, FakeClient.calls), (0, 0, 6))

    def test_seed_plan_is_read_only_and_counts_cases_instead_of_responses(self):
        FakeClient.outcomes = ['error', 'ok', 'ok']
        self.run_probe(target=2)
        new_dir = 'data/runs/request-probe-400-v001'
        args = self.args(cases=6, seed='data/runs/request-probe-50-v001', output_dir=new_dir, run=False)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(probe.execute(args), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result['additional_cases_needed'], 3)
        self.assertEqual(result['processed_cases'], 3)
        self.assertEqual(result['responses_received'], 2)
        self.assertFalse((self.workspace / new_dir).exists())

    def test_seed_configuration_must_match(self):
        self.run_probe(target=2)
        with self.assertRaises(ValueError):
            self.run_probe(cases=6, seed='data/runs/request-probe-50-v001',
                           output_dir='data/runs/request-probe-400-v001', delay=20)

    def test_input_error_counts_in_fixed_sample(self):
        (self.workspace / 'request-0.json').write_text('{}')
        code, _, _ = self.run_probe(cases=2)
        self.assertEqual(code, 0)
        self.assertEqual(self.summary()['processed_cases'], 2)
        self.assertEqual(self.summary()['responses_received'], 1)
        self.assertEqual(FakeClient.calls, 1)


if __name__ == '__main__':
    unittest.main()
