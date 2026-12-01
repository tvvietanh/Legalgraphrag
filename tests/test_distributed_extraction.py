"""Synthetic portable-package, allocation and hostile archive tests."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / 'src'))
from vnlegal.distributed_extraction import build, import_results, partition, read, save, write_array
from vnlegal.task7_inputs import file_sha
from vnlegal.token_budget import TokenLedger


class DistributedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def fixture(self):
        r = self.root
        base = r / 'data/runs/request-corpus-v001'
        save(base / 'state.json', dict(status='operator_stopped', jobs=[]))
        save(base / 'stop-requested.json', dict(reason='user_requested_distributed_labor_split'))
        (base / 'scope-case-ids.txt').write_text('\n'.join('cbba:' + str(i) for i in range(6)) + '\n')
        (base / 'driver.lock').touch()
        old = r / 'data/runs/kb-extraction-500-v001'
        save(old / 'manifest.json', dict(model='fixture-model', ledger='data/original.sqlite3'))
        save(old / 'summary.json', dict(rows=[dict(case_id='cbba:0', status='request_uncertain')]))
        (old / 'runner.lock').touch()
        ledger = TokenLedger(r / 'data/original.sqlite3', 60000000)
        ledger.reserve('previous', 'fixture', 40)
        ledger.settle('previous', dict(prompt_tokens=10, completion_tokens=20, total_tokens=30), success=True)
        release = r / 'data/source'
        files = {}
        cases, refs, sources = [], [], []
        for i in range(6):
            uri = 'data/text-' + str(i) + '.txt'
            (r / uri).write_text('Tài liệu giả lập ' + str(i))
            cid, sid = 'cbba:' + str(i), 'source:' + str(i)
            cases.append(dict(case_id=cid, facts='Nội dung giả lập'))
            refs.append(dict(subject_id=cid, source_id=sid, field='facts', order=0, role='source_text', char_start=0, char_end=5))
            sources.append(dict(source_id=sid, uri=uri, sha256=file_sha(r / uri)))
        for name, rows in [('cases.json', cases), ('references.json', refs), ('sources.json', sources)]:
            rel = 'cases/shard-00/' + name
            files[rel] = write_array(release / rel, rows)
        save(release / 'release-manifest.json', dict(schema_version='task7-compact-v1', files=files, scope={'case_records': 6}))
        save(release / 'validation.json', dict(status='passed'))
        save(r / 'data/manifests/task7-compact-active.json', dict(release='data/source',
            manifest_sha256=file_sha(release / 'release-manifest.json'), validation_sha256=file_sha(release / 'validation.json')))
        return ledger

    def test_partition_covers_remaining_once(self):
        groups = partition(list('abcdefg'), ['a'], ['b'])
        a, b = map(set, groups.values())
        self.assertFalse(a & b)
        self.assertEqual(a | b, set('cdefg'))
        self.assertLessEqual(abs(len(a) - len(b)), 1)
        with self.assertRaises(ValueError):
            partition(['a', 'a'], [])

    def test_build_preserves_old_ledger_and_ships_no_secret(self):
        ledger = self.fixture()
        before = file_sha(ledger.path)
        out = self.root / 'data/export'
        receipt = build(self.root, CODE, out, assignment_id='fixture-v001', base_url='https://example.invalid/v1')
        self.assertEqual(receipt['total_new_assigned_cases'], 5)
        self.assertEqual(receipt['overlap_cases'], 0)
        self.assertEqual(file_sha(ledger.path), before)
        for name in ('labor-a', 'labor-b'):
            package = out / name
            result = subprocess.run([sys.executable, str(package / 'worker.py'), 'verify'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(TokenLedger(package / 'data/runs/kb-autonomous-v001/token-ledger.sqlite3', 30000000).status()['accounted_tokens'], 0)
            self.assertFalse((package / 'Others/config/xai247.credentials.local.json').exists())
            with tarfile.open(out / (name + '.tar.gz')) as archive:
                self.assertFalse(any(m.name.endswith('credentials.local.json') for m in archive))
        with self.assertRaises(ValueError):
            build(self.root, CODE, self.root / 'data/repeated', assignment_id='fixture-v001', base_url='https://example.invalid/v1')
        # Existing active claims prevent a second allocation of the same remaining IDs.
        with self.assertRaises(ValueError):
            build(self.root, CODE, self.root / 'data/second', assignment_id='fixture-v002', base_url='https://example.invalid/v1')

    def test_portable_worker_honors_sealed_concurrency_without_resetting_budget(self):
        self.fixture()
        out = self.root / 'data/export'
        build(self.root, CODE, out, assignment_id='fixture-v001', base_url='https://example.invalid/v1')
        package = out / 'labor-a'
        config_path, assignment_path = package / 'config/worker.json', package / 'assignment.json'
        config, assignment = read(config_path), read(assignment_path)
        ledger = TokenLedger(package / 'data/runs/kb-autonomous-v001/token-ledger.sqlite3', 30000000)
        ledger.reserve('preserved-response', 'fixture', 100)
        ledger.settle('preserved-response', dict(prompt_tokens=10, completion_tokens=10, total_tokens=20), success=True)
        config['wave_size'] = 20
        save(config_path, config)
        assignment['files']['config/worker.json'] = file_sha(config_path)
        save(assignment_path, assignment)
        result = subprocess.run([sys.executable, str(package / 'worker.py'), 'status'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        status = json.loads(result.stdout)
        self.assertEqual(status['plan']['max_parallel_requests'], 20)
        self.assertEqual(status['plan']['shared_accounted_tokens'], 20)
        self.assertEqual(status['plan']['shared_token_limit'], 30000000)
        # Re-pinning config alone is insufficient to silently raise an allocation.
        config['token_limit'] = 50000000
        save(config_path, config)
        assignment['files']['config/worker.json'] = file_sha(config_path)
        save(assignment_path, assignment)
        denied = subprocess.run([sys.executable, str(package / 'worker.py'), 'status'], capture_output=True, text=True)
        self.assertEqual(denied.returncode, 2)
        self.assertEqual(ledger.status()['accounted_tokens'], 20)

    def test_export_requires_old_driver_stopped(self):
        self.fixture()
        save(self.root / 'data/runs/request-corpus-v001/state.json', dict(status='running', jobs=[]))
        with self.assertRaises(ValueError):
            build(self.root, CODE, self.root / 'data/export', assignment_id='fixture-v001', base_url='https://example.invalid/v1')

    def test_import_rejects_traversal_and_links(self):
        assignment = self.root / 'assignment.json'
        save(assignment, dict(worker='labor-a', assignment_id='fixture'))
        for name, kind in [('../escape', tarfile.REGTYPE), ('data/runs/link', tarfile.SYMTYPE)]:
            archive = self.root / ('bad-' + str(kind) + '.tar.gz')
            with tarfile.open(archive, 'w:gz') as f:
                m = tarfile.TarInfo(name)
                m.type = kind
                m.linkname = '/etc/passwd' if kind == tarfile.SYMTYPE else ''
                f.addfile(m, io.BytesIO(b''))
            with self.assertRaises(ValueError):
                import_results(self.root, archive, assignment, self.root / 'import')

    def test_import_result_summary_once_without_touching_ledger(self):
        package = self.root / 'worker'
        assignment = dict(worker='labor-b', assignment_id='fixture-v001')
        save(package / 'assignment.json', assignment)
        scope = package / 'data/runs/request-corpus-v001/scope-case-ids.txt'
        scope.parent.mkdir(parents=True)
        scope.write_text('cbba:7\n')
        archive = self.root / 'results.tar.gz'
        row = dict(case_id='cbba:7', status='technical_pass', response_received=True,
                   artifact_dir='data/runs/request-corpus-v001-job-00001/responses/fixture')
        with tarfile.open(archive, 'w:gz') as stream:
            for name, value in [('assignment.json', assignment),
                ('data/runs/request-corpus-v001-job-00001/summary.json', {'rows': [row]})]:
                data = json.dumps(value).encode()
                member = tarfile.TarInfo(name)
                member.size = len(data)
                stream.addfile(member, io.BytesIO(data))
        result = import_results(self.root, archive, package / 'assignment.json', self.root / 'new-parent/import')
        self.assertEqual(result['responses_received'], 1)
        saved = read(self.root / result['summary'])
        self.assertTrue(saved['rows'][0]['artifact_dir'].startswith('new-parent/import/'))
        with self.assertRaises(ValueError):
            import_results(self.root, archive, package / 'assignment.json', self.root / 'new-parent/import')


if __name__ == '__main__':
    unittest.main()
