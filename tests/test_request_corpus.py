"""Full corpus scope, bounded preparation, multi-chunk resume and budget safety."""
import argparse
import contextlib
import importlib.util
import io
import json
import sqlite3
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
def module(name,path):
 spec=importlib.util.spec_from_file_location(name,path);obj=importlib.util.module_from_spec(spec);spec.loader.exec_module(obj);return obj
corpus=module('corpus_test',ROOT/'scripts/run-request-corpus.py')
fixtures=module('remaining_test_fixtures',ROOT/'tests/test_request_remaining.py')


class CorpusTests(unittest.TestCase):
    write=fixtures.RemainingTests.write
    def setUp(self):
        fixtures.RemainingTests.setUp(self)
        owner=self;previous=self.release
        class Release(previous):
            def __init__(self,workspace):
                super().__init__(workspace);self.manifest['scope']={'case_records':len(owner.records)}
        self.release=Release
        self.args=argparse.Namespace(workspace=self.workspace,name='request-corpus-v001',chunk_size=2,action='prepare')
        with contextlib.redirect_stdout(io.StringIO()):corpus.initialize(self.args,self.release)
        self.corpus_base=self.workspace/'data/runs/request-corpus-v001'
    def run_driver(self,prepare_fn=None,run_fn=None):
        self.args.action='run'
        with patch.object(corpus.runner,'configured_credentials',return_value=contextlib.nullcontext()), \
             patch.object(corpus.runner,'OpenAICompatibleJsonModel',fixtures.fixture.FakeClient), \
             patch.object(corpus.runner,'quality',side_effect=fixtures.fixture.fixture_quality), \
             patch.object(corpus.runner.time,'sleep'),contextlib.redirect_stdout(io.StringIO()):
            return corpus.execute(self.args,release_factory=self.release,
                prepare_fn=prepare_fn or corpus.prep.prepare,run_fn=run_fn or corpus.runner.execute)
    def test_whole_corpus_scope_is_exact_and_plan_is_read_only(self):
        result,pending=corpus.coverage(self.args)
        self.assertEqual(result['scope_cases'],5)
        self.assertEqual(result['cases_previously_recorded'],2)
        self.assertEqual(pending,['cbba:3','cbba:4','cbba:5'])
        self.assertFalse((self.corpus_base/'state.json').exists())
        self.assertEqual(fixtures.fixture.FakeClient.calls,0)
    def test_runs_small_chunks_and_preserves_blocked_cases(self):
        before=self.ledger.status()['limit']
        self.assertEqual(self.run_driver(),0)
        state=corpus.common.read(self.corpus_base/'state.json')
        self.assertEqual(state['status'],'completed_ready_scope')
        self.assertEqual(len(state['jobs']),2)
        self.assertEqual(fixtures.fixture.FakeClient.calls,2)
        result,pending=corpus.coverage(self.args)
        self.assertEqual(result['cases_previously_recorded'],4)
        self.assertEqual(result['input_blocked_pending_later_work'],1)
        self.assertEqual(pending,[])
        self.assertEqual(self.ledger.status()['limit'],before)
        self.assertEqual(self.run_driver(),0)
        self.assertEqual(fixtures.fixture.FakeClient.calls,2)
    def test_case_limit_includes_existing_scope_history(self):
        self.args.max_cases=3
        self.assertEqual(self.run_driver(),0)
        self.assertEqual(fixtures.fixture.FakeClient.calls,1)
        state=corpus.common.read(self.corpus_base/'state.json')
        self.assertEqual(state['status'],'case_limit_reached')
        plan,_=corpus.coverage(self.args)
        self.assertEqual(plan['cases_previously_recorded'],3)
        self.assertEqual(plan['cases_remaining_until_limit'],0)
        self.assertEqual(self.run_driver(),0)
        self.assertEqual(fixtures.fixture.FakeClient.calls,1)
    def test_rolling_policy_is_pinned_across_chunks_and_resume(self):
        self.args.scheduling='rolling'
        self.assertEqual(self.run_driver(),0)
        state=corpus.common.read(self.corpus_base/'state.json')
        self.assertEqual(state['configuration']['scheduling'],'rolling')
        for job in state['jobs']:
            p=self.workspace/job['path']/'summary.json'
            if p.exists():self.assertEqual(corpus.common.read(p)['configuration']['scheduling'],'rolling')
        self.args.scheduling=None
        self.assertEqual(self.run_driver(),0)
        self.assertEqual(fixtures.fixture.FakeClient.calls,2)
        result,_=corpus.coverage(self.args)
        self.assertEqual(result['scheduling'],'rolling')
    def test_budget_exhaustion_never_creates_a_new_chunk(self):
        self.ledger.reserve('held','fixture',10000000);self.ledger.settle('held')
        self.assertEqual(self.run_driver(),2)
        state=corpus.common.read(self.corpus_base/'state.json')
        self.assertEqual(state['status'],'budget_exhausted');self.assertEqual(state['jobs'],[])
        self.assertEqual(fixtures.fixture.FakeClient.calls,0)
        self.assertEqual(self.ledger.status()['limit'],10000000)
    def test_scope_status_allows_current_inflight_rows(self):
        p=self.workspace/'data/runs/active-summary';p.mkdir()
        self.write(p/'summary.json',{'rows':[{'case_id':'cbba:3','status':'requesting'}]})
        result,pending=corpus.coverage(self.args)
        self.assertEqual(result['cases_previously_recorded'],3)
        self.assertNotIn('cbba:3',pending)
    def test_resume_after_interrupted_preparation_keeps_partial_files(self):
        partial=[]
        def fail(args,release_factory):
            path=self.workspace/args.output_dir/'input-cohort';path.mkdir()
            marker=path/'partial-input.txt';marker.write_text('keep me');partial.append(marker)
            raise OSError('fixture')
        with self.assertRaises(OSError):self.run_driver(prepare_fn=fail)
        self.assertEqual(self.run_driver(),0)
        self.assertEqual(partial[0].read_text(),'keep me')
        state=corpus.common.read(self.corpus_base/'state.json')
        self.assertEqual(state['jobs'][0]['status'],'abandoned_preparation')
        self.assertEqual(fixtures.fixture.FakeClient.calls,2)
    def test_scope_tampering_is_rejected(self):
        (self.corpus_base/'scope-case-ids.txt').write_text('cbba:999\n')
        with self.assertRaises(ValueError):corpus.coverage(self.args)
    def test_stop_file_never_sends_a_request(self):
        self.write(self.corpus_base/'stop-requested.json',{'reason':'fixture'})
        self.assertEqual(self.run_driver(),2)
        self.assertEqual(fixtures.fixture.FakeClient.calls,0)
    def test_distributed_claims_block_old_full_scope_driver(self):
        (self.workspace/'data/distributed').mkdir(parents=True)
        self.write(self.workspace/'data/distributed/assignments-v001.json',
            {'allocations':[{'assignment_id':'fixture','status':'assigned'}]})
        self.assertEqual(self.run_driver(),2)
        self.assertEqual(fixtures.fixture.FakeClient.calls,0)
        self.assertFalse((self.corpus_base/'state.json').exists())
    def test_source_model_change_blocks_before_post(self):
        path=self.source/'manifest.json';manifest=corpus.common.read(path);manifest['model']='different'
        self.write(path,manifest)
        with self.assertRaises(ValueError):self.run_driver()
        self.assertEqual(fixtures.fixture.FakeClient.calls,0)

    def test_explicit_budget_increase_has_backup_and_preserves_old_spending(self):
        self.ledger.reserve('unknown','fixture',40);self.ledger.settle('unknown')
        self.write(self.corpus_base/'state.json',{'status':'budget_exhausted','jobs':[{'status':'budget_exhausted'}]})
        self.args.action='set-budget';self.args.total_token_limit=60000000
        with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(corpus.execute(self.args),0)
        limit,snapshot=corpus.common.ledger_snapshot(self.workspace/'ledger.sqlite3')
        self.assertEqual(limit,60000000)
        self.assertEqual(snapshot['unknown'],{'charged':40,'status':'uncertain'})
        backups=list((self.workspace/'data/backups/token-ledger').glob('*.sqlite3'))
        self.assertEqual(len(backups),1)
        with sqlite3.connect(backups[0]) as db:
            self.assertEqual(db.execute('SELECT token_limit FROM settings').fetchone()[0],10000000)
            self.assertEqual(db.execute('SELECT charged,status FROM requests WHERE id=?',('unknown',)).fetchone(),(40,'uncertain'))
        state=corpus.common.read(self.corpus_base/'state.json')
        self.assertEqual(state['status'],'ready_to_resume')
        with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(corpus.execute(self.args),0)
        self.assertEqual(len(list((self.workspace/'data/backups/token-ledger').glob('*.sqlite3'))),1)
        self.assertEqual(fixtures.fixture.FakeClient.calls,0)

    def test_budget_change_is_rejected_while_worker_holds_lock(self):
        import fcntl
        self.args.action='set-budget';self.args.total_token_limit=60000000
        with (self.source/'runner.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):corpus.execute(self.args)
        limit,_=corpus.common.ledger_snapshot(self.workspace/'ledger.sqlite3')
        self.assertEqual(limit,10000000)

    def test_budget_action_requires_explicit_total(self):
        self.args.action='set-budget'
        with self.assertRaises(ValueError):corpus.execute(self.args)

    def test_change_concurrency_keeps_response_rows_and_old_configuration_backup(self):
        self.run_driver();state=corpus.common.read(self.corpus_base/'state.json')
        state['jobs']=state['jobs'][:1];state['jobs'][0]['status']='operator_stopped';state['status']='operator_stopped'
        self.write(self.corpus_base/'state.json',state)
        job=self.workspace/state['jobs'][0]['path'];summary=corpus.common.read(job/'summary.json')
        summary['status']='operator_stopped';self.write(job/'summary.json',summary)
        original_rows=summary['rows'];calls=fixtures.fixture.FakeClient.calls
        self.args.action='set-concurrency';self.args.wave_size=20
        with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(corpus.execute(self.args),0)
        changed=corpus.common.read(job/'summary.json');state=corpus.common.read(self.corpus_base/'state.json')
        self.assertEqual(changed['rows'],original_rows)
        self.assertEqual(changed['configuration']['wave_size'],20)
        self.assertEqual(state['configuration']['wave_size'],20)
        self.assertEqual(state['status'],'ready_to_resume')
        backups=list((self.workspace/'data/backups/concurrency').glob('*/job-summary.json'))
        self.assertEqual(len(backups),1)
        self.assertEqual(corpus.common.read(backups[0])['configuration']['wave_size'],5)
        with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(corpus.execute(self.args),0)
        self.assertEqual(fixtures.fixture.FakeClient.calls,calls)

    def test_resume_uses_stored_concurrency_without_repeating_flag(self):
        state={'status':'prepared','jobs':[],'configuration':{'chunk_size':2,'timeout':300,'wave_size':5,
            'delay_seconds':2,'budget_per_chunk':10000000}}
        self.write(self.corpus_base/'state.json',state)
        self.args.action='set-concurrency';self.args.wave_size=15
        with contextlib.redirect_stdout(io.StringIO()):corpus.execute(self.args)
        self.args.wave_size=None
        self.assertEqual(self.run_driver(),0)
        state=corpus.common.read(self.corpus_base/'state.json')
        for job in state['jobs']:
            summary=corpus.common.read(self.workspace/job['path']/'summary.json')
            self.assertEqual(summary['configuration']['wave_size'],15)

    def test_concurrency_change_refuses_active_worker(self):
        import fcntl
        self.args.action='set-concurrency';self.args.wave_size=15
        with (self.source/'runner.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):corpus.execute(self.args)

    def test_diagnose_is_readonly_for_ledger_and_never_loads_model_credentials(self):
        self.args.action='diagnose';before=corpus.prep.file_sha(self.workspace/'ledger.sqlite3')
        with patch.object(corpus.runner,'configured_credentials') as credentials,contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(corpus.execute(self.args),0)
        credentials.assert_not_called()
        result=json.loads(output.getvalue())
        self.assertEqual(result['quick_check'],['ok']);self.assertFalse(result['model_api_called'])
        self.assertEqual(corpus.prep.file_sha(self.workspace/'ledger.sqlite3'),before)

    def test_fatal_sqlite_error_writes_safe_diagnostic_file(self):
        self.args.action='run'
        try:raise sqlite3.OperationalError('fixture-private-text')
        except sqlite3.OperationalError as exc:
            with contextlib.redirect_stderr(io.StringIO()):corpus.report_fatal(self.args,exc)
        files=list((self.corpus_base/'diagnostics').glob('fatal-*.json'))
        self.assertEqual(len(files),1)
        self.assertNotIn('fixture-private-text',files[0].read_text())


if __name__=='__main__':unittest.main()
