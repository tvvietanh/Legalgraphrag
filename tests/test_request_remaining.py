"""Explicit scope preparation without guessing IDs or changing shared budgets."""
import argparse
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
def module(name,path):
 spec=importlib.util.spec_from_file_location(name,path);obj=importlib.util.module_from_spec(spec);spec.loader.exec_module(obj);return obj
prepare=module('remaining_prepare_test',ROOT/'scripts/prepare-request-remaining.py')
runner=module('remaining_run_test',ROOT/'scripts/run-request-remaining.py')
fixture=module('remaining_fixtures',ROOT/'tests/test_request_probe_50.py')


class RemainingTests(unittest.TestCase):
    write=fixture.ProbeTests.write
    def setUp(self):
        fixture.ProbeTests.setUp(self)
        (self.source/'runner.lock').touch()
        self.case_list=self.workspace/'case-scope.txt'
        self.case_list.write_text('cbba:1\ncbba:2\ncbba:3\ncbba:4\ncbba:5\ncbba:999\n')
        self.write(self.source/'summary.json',{'rows':[{'case_id':'cbba:1','status':'technical_pass'},
                                                     {'case_id':'cbba:2','status':'request_uncertain'}]})
        self.run_dir=self.workspace/'data/runs/request-remaining-v001'
        self.base=self.workspace/'data/test-release';self.base.mkdir(parents=True)
        self.write(self.base/'release-manifest.json',{})
        self.records=[];self.refs=[];self.sources=[]
        for i in range(1,6):
            cid=f'cbba:{i}';text=(f'Ngày 01/01/2020 A lấy chiếc xe số {i} rồi giao cho B. '*20).strip()
            if i==5:text='Short'
            source=self.base/f'source-{i}.txt';source.write_text(text)
            self.records.append({'case_id':cid,'facts':text})
            self.refs.append({'subject_id':cid,'field':'facts','source_id':f'source:{i}',
                'order':0,'role':'source_text','char_start':0,'char_end':len(text)})
            self.sources.append({'source_id':f'source:{i}','uri':str(source.relative_to(self.workspace)),
                                 'sha256':prepare.file_sha(source)})
        owner=self
        class Release:
            def __init__(self,workspace):
                self.base=owner.base;self.manifest={'files':{'cases/shard-00/cases.json':{}}}
            def rows(self,name):
                if name.endswith('/cases.json'):return iter(owner.records)
                if name.endswith('/references.json'):return iter(owner.refs)
                if name.endswith('/sources.json'):return iter(owner.sources)
                raise AssertionError(name)
            def path(self,name):return owner.workspace/name
        self.release=Release
    def args(self):
        return argparse.Namespace(workspace=self.workspace,case_list='case-scope.txt',output_dir='data/runs/request-remaining-v001')
    def do_prepare(self):
        with contextlib.redirect_stdout(io.StringIO()):return prepare.prepare(self.args(),self.release)
    def test_explicit_ids_preserve_old_errors_and_account_for_all_requested_cases(self):
        before=prepare.file_sha(self.source/'summary.json');ledger_before=self.ledger.status()
        result=self.do_prepare();scope=result['scope']
        self.assertEqual(scope['requested_cases'],6)
        self.assertEqual(scope['previously_attempted_in_requested_scope'],2)
        self.assertEqual(scope['new_ready_cases'],2)
        self.assertEqual(scope['blocked_cases_pending_later_work'],2)
        entries=[json.loads(x) for x in (self.run_dir/'input-cohort/selection.jsonl').read_text().splitlines()]
        self.assertEqual({e['case_id'] for e in entries},{'cbba:3','cbba:4'})
        blocked=[json.loads(x) for x in (self.run_dir/'input-cohort/input-blocked.jsonl').read_text().splitlines()]
        self.assertEqual({e['case_id'] for e in blocked},{'cbba:5','cbba:999'})
        self.assertEqual(result['cumulative_target'],4)
        self.assertEqual(prepare.file_sha(self.source/'summary.json'),before)
        self.assertEqual(self.ledger.status(),ledger_before)
        coverage=runner.scope_status(self.workspace,'data/runs/request-remaining-v001')
        self.assertFalse(coverage['requested_scope_fully_attempted'])
        self.assertEqual(coverage['new_ready_cases_remaining'],2)
        # Prepared format is accepted by the already-tested wave coordinator.
        manifest,entries=runner.wave.load_inputs(self.workspace,self.run_dir)
        self.assertEqual(len(entries),2)
    def test_read_case_ids_formats(self):
        for content in ['cbba:1\ncbba:2\n','["cbba:1", {"case_id":"cbba:2"}]',
                        '{"case_id":"cbba:1"}\n{"case_id":"cbba:2"}\n']:
            self.case_list.write_text(content)
            self.assertEqual(prepare.case_ids(self.case_list),['cbba:1','cbba:2'])
    def test_duplicate_or_unrecognized_ids_rejected(self):
        for content in ['','cbba:1\ncbba:1','../../credentials','[12]']:
            self.case_list.write_text(content)
            with self.assertRaises(ValueError):prepare.case_ids(self.case_list)
        self.assertFalse(self.run_dir.exists())
    def test_scope_manifest_does_not_claim_blocked_cases_complete(self):
        self.do_prepare()
        self.write(self.run_dir/'summary.json',{'rows':[{'status':'technical_pass'},{'status':'validation_failed'}]})
        coverage=runner.scope_status(self.workspace,'data/runs/request-remaining-v001')
        self.assertTrue(coverage['all_ready_cases_attempted'])
        self.assertFalse(coverage['requested_scope_fully_attempted'])
    def test_tampering_with_frozen_scope_is_rejected(self):
        self.do_prepare();(self.run_dir/'input-cohort/requested-case-ids.txt').write_text('cbba:6\n')
        with self.assertRaises(ValueError):runner.scope_status(self.workspace,'data/runs/request-remaining-v001')
    def test_existing_preparation_is_never_overwritten(self):
        self.do_prepare();original=prepare.file_sha(self.run_dir/'input-cohort/manifest.json')
        with self.assertRaises(FileExistsError):self.do_prepare()
        self.assertEqual(prepare.file_sha(self.run_dir/'input-cohort/manifest.json'),original)
    def test_unknown_ids_do_not_expand_to_entire_corpus(self):
        self.case_list.write_text('cbba:999\n');result=self.do_prepare()
        self.assertEqual(result['count'],0)
        self.assertEqual(result['scope']['blocked_cases_pending_later_work'],1)
        self.assertEqual(result['scope']['requested_cases'],1)
    def test_active_old_runner_prevents_preparation(self):
        import fcntl
        with (self.source/'runner.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):self.do_prepare()
        self.assertFalse((self.run_dir/'input-cohort').exists())


if __name__=='__main__':unittest.main()
