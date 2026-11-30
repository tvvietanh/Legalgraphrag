"""Five-way wave scheduling with real local ledger and synthetic responses."""
import argparse
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
def module(name,path):
 spec=importlib.util.spec_from_file_location(name,path);result=importlib.util.module_from_spec(spec);spec.loader.exec_module(result);return result
probe=module('probe1000',ROOT/'scripts/run-request-probe-1000.py')
fixture=module('probe50fixtures',ROOT/'tests/test_request_probe_50.py')


class WaveTests(unittest.TestCase):
    write=fixture.ProbeTests.write
    def setUp(self):
        fixture.ProbeTests.setUp(self)
        self.run_dir=self.workspace/'data/runs/request-probe-1000-v002';inputs=self.run_dir/'input-cohort';inputs.mkdir(parents=True)
        selected=self.entries[:6]
        (inputs/'selection.jsonl').write_text('\n'.join(map(json.dumps,selected)))
        self.write(inputs/'manifest.json',{'count':6,'cumulative_target':1000,'baseline_unique_cases':994,
            'baseline_case_ids':[f'baseline:{i}' for i in range(994)],
            'baseline':[{'path':str((self.source/'summary.json').relative_to(self.workspace)),
                         'sha256':probe.sha256(self.source/'summary.json')}],
            'selection_sha256':probe.sha256(inputs/'selection.jsonl'),'ledger':'ledger.sqlite3','model':'fixture'})
        self.baseline_hash=probe.sha256(self.source/'summary.json')
    def args(self,**overrides):
        result=argparse.Namespace(workspace=self.workspace,output_dir='data/runs/request-probe-1000-v002',
            wave_size=5,delay_seconds=0,timeout=300,stop_new_at='',max_accounted_tokens=3500000,
            run=True,status=False)
        for k,v in overrides.items():setattr(result,k,v)
        return result
    def run_probe(self,**overrides):
        with patch.object(probe,'configured_credentials',return_value=contextlib.nullcontext()) as credentials, \
             patch.object(probe,'OpenAICompatibleJsonModel',fixture.FakeClient), \
             patch.object(probe,'quality',side_effect=fixture.fixture_quality),contextlib.redirect_stdout(io.StringIO()):
            code=probe.execute(self.args(**overrides))
        return code,credentials.call_count
    def summary(self):return probe.common.read(self.run_dir/'summary.json')
    def test_five_in_parallel_barrier_then_next_wave(self):
        gate=threading.Event();mutex=threading.Lock();active=0;maximum=0;started=0
        original=fixture.FakeClient.generate_raw
        def generate(client,*args):
            nonlocal active,maximum,started
            with mutex:
                active+=1;started+=1;maximum=max(maximum,active);position=started
                if active==5:gate.set()
            if position<=5 and not gate.wait(3):raise AssertionError('Five workers never ran concurrently')
            try:return original(client,*args)
            finally:
                with mutex:active-=1
        with patch.object(fixture.FakeClient,'generate_raw',generate):
            code,_=self.run_probe(delay_seconds=.02)
        summary=self.summary()
        self.assertEqual(code,0);self.assertEqual(maximum,5)
        self.assertEqual(summary['processed_new_cases'],6)
        self.assertEqual(summary['cumulative_cases_recorded'],1000)
        self.assertEqual([w['cases'] for w in summary['waves']],[5,1])
        from datetime import datetime
        first=summary['waves'][0];last=summary['rows'][-1]
        self.assertGreaterEqual((datetime.fromisoformat(last['started_at'])-datetime.fromisoformat(first['finished_at'])).total_seconds(),.019)
        self.assertEqual(self.ledger.status()['requests'],{'succeeded':6})
        self.assertEqual(probe.sha256(self.source/'summary.json'),self.baseline_hash)
    def test_failures_and_bad_quality_count_as_attempts(self):
        fixture.FakeClient.outcomes=['error','partial','quality','invalid','length','ok']
        code,_=self.run_probe()
        summary=self.summary()
        self.assertEqual(code,0);self.assertEqual(summary['processed_new_cases'],6)
        self.assertEqual(summary['responses_received_new_run'],4)
        self.assertEqual(summary['counts']['request_uncertain'],2)
        self.assertEqual(summary['counts']['validation_failed'],1)
        self.assertEqual(summary['cumulative_cases_recorded'],1000)
        self.assertEqual(len({r['request_id'] for r in summary['rows']}),6)
    def test_resume_completed_does_not_load_credentials_or_send(self):
        self.run_probe();calls=fixture.FakeClient.calls
        code,credentials=self.run_probe()
        self.assertEqual((code,credentials,fixture.FakeClient.calls),(0,0,calls))
    def test_budget_blocks_before_any_post(self):
        code,_=self.run_probe(max_accounted_tokens=1)
        self.assertEqual(code,2);self.assertEqual(fixture.FakeClient.calls,0)
        self.assertEqual(self.summary()['status'],'budget_exhausted')
    def test_shared_pending_reservations_are_accounted_before_next_wave(self):
        self.run_probe()
        summary=self.summary()
        self.assertEqual(summary['accounted_tokens_new_run'],12)
        self.assertEqual(self.ledger.status()['accounted_tokens'],12)
    def test_plan_is_read_only(self):
        code,credentials=self.run_probe(run=False)
        self.assertEqual((code,credentials,fixture.FakeClient.calls),(0,0,0))
        self.assertFalse((self.run_dir/'summary.json').exists())
    def test_expired_cutoff_never_loads_credentials(self):
        code,credentials=self.run_probe(stop_new_at='2000-01-01T00:00:00+00:00')
        self.assertEqual((code,credentials,fixture.FakeClient.calls),(2,0,0))
        self.assertEqual(self.summary()['status'],'time_window_closed')
    def test_original_runner_lock_blocks_concurrent_launch(self):
        import fcntl
        with (self.source/'runner.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):self.run_probe()
        self.assertEqual(fixture.FakeClient.calls,0)
    def test_existing_ledger_request_is_not_sent_again(self):
        request=probe.common.read(self.workspace/'request-0.json')
        identifier,_,reservation=probe.common.fingerprint('fixture',request)
        self.ledger.reserve(identifier,'fixture',reservation);self.ledger.settle(identifier)
        code,_=self.run_probe()
        self.assertEqual(code,0);self.assertEqual(fixture.FakeClient.calls,5)
        self.assertEqual(self.summary()['rows'][0]['status'],'request_uncertain')
        self.assertEqual(self.summary()['status'],'completed')

    def test_response_saved_before_checkpoint_is_recovered_without_any_post(self):
        self.run_probe();original=self.summary();calls=fixture.FakeClient.calls
        for row in original['rows']:
            row.update(status='requesting',response_received=False,usage=[])
        self.write(self.run_dir/'summary.json',original)
        code,credentials=self.run_probe()
        self.assertEqual((code,credentials,fixture.FakeClient.calls),(0,0,calls))
        self.assertEqual(self.summary()['responses_received_new_run'],6)
        self.assertEqual(self.summary()['responses_recovered_offline'],6)

    def test_complete_cache_recovers_even_if_metadata_and_ledger_settlement_were_interrupted(self):
        self.run_probe();summary=self.summary();row=summary['rows'][0];folder=self.workspace/row['artifact_dir']
        original_output=(folder/'output.json').read_bytes()
        # Keep the real complete cache while emulating a crash before settlement
        # and before per-case metadata/summary publication.
        row.update(status='requesting',response_received=False,usage=[])
        self.write(folder/'metadata.json',row)
        with self.ledger.connect() as db:
            db.execute("UPDATE requests SET status='reserved',charged=reservation WHERE id=?",(row['request_id'],))
        self.write(self.run_dir/'summary.json',summary);calls=fixture.FakeClient.calls
        code,_=self.run_probe()
        self.assertEqual(code,0);self.assertEqual(fixture.FakeClient.calls,calls)
        self.assertEqual(self.summary()['responses_received_new_run'],6)
        self.assertEqual(self.ledger.request_status(row['request_id'])['charged'],2)
        self.assertEqual((folder/'output.json').read_bytes(),original_output)

    def test_orphan_complete_response_is_recovered_during_admission(self):
        self.run_probe();summary=self.summary();last=summary['rows'].pop()
        summary['status']='running';self.write(self.run_dir/'summary.json',summary)
        calls=fixture.FakeClient.calls;code,_=self.run_probe()
        self.assertEqual(code,0);self.assertEqual(fixture.FakeClient.calls,calls)
        self.assertEqual(self.summary()['rows'][-1]['request_id'],last['request_id'])
        self.assertTrue(self.summary()['rows'][-1]['recovery'])

    def test_explicit_provider_quota_stops_after_current_wave(self):
        def reject(client,*args):
            fixture.FakeClient.calls+=1;client.calls_started+=1
            client.last_http_error={'status':429,'body_redacted':'{"error":{"code":"insufficient_quota"}}'}
            raise probe.RemoteModelError('Remote generation rejected: HTTP_429')
        with patch.object(fixture.FakeClient,'generate_raw',reject):code,_=self.run_probe()
        self.assertEqual(code,2);self.assertEqual(fixture.FakeClient.calls,5)
        self.assertEqual(self.summary()['status'],'provider_budget_exhausted')

    def test_corrupt_metadata_does_not_hide_valid_response_cache(self):
        self.run_probe();summary=self.summary();row=summary['rows'][0];folder=self.workspace/row['artifact_dir']
        (folder/'metadata.json').write_text('broken metadata')
        row.update(status='requesting',response_received=False)
        self.write(self.run_dir/'summary.json',summary);calls=fixture.FakeClient.calls
        code,_=self.run_probe()
        self.assertEqual(code,0);self.assertEqual(fixture.FakeClient.calls,calls)
        self.assertEqual(self.summary()['responses_received_new_run'],6)
        self.assertEqual((folder/'metadata.json').read_text(),'broken metadata')

    def test_complete_raw_json_can_recover_without_response_cache(self):
        self.run_probe();summary=self.summary();row=summary['rows'][0];folder=self.workspace/row['artifact_dir']
        usage=row['usage'][0]
        self.write(folder/'raw-response.json',{'model':'fixture','usage':usage,
            'choices':[{'finish_reason':'stop','message':{'content':'{"fixture":true}'}}]})
        (self.workspace/'data/runs/kb-autonomous-v001/responses'/(row['request_id']+'.json')).unlink()
        row.update(status='requesting',response_received=False,usage=[]);self.write(folder/'metadata.json',row)
        self.write(self.run_dir/'summary.json',summary);calls=fixture.FakeClient.calls
        code,_=self.run_probe()
        self.assertEqual(code,0);self.assertEqual(fixture.FakeClient.calls,calls)
        self.assertEqual(self.summary()['responses_received_new_run'],6)
        self.assertEqual(self.summary()['rows'][0]['recovery']['kind'],'json')

    def test_fifteen_parallel_requests_then_barrier_before_next_wave(self):
        inputs=self.run_dir/'input-cohort'
        (inputs/'selection.jsonl').write_text('\n'.join(map(json.dumps,self.entries[:20])))
        manifest=probe.common.read(inputs/'manifest.json')
        manifest.update(count=20,baseline_unique_cases=980,baseline_case_ids=[f'baseline:{i}' for i in range(980)],
            selection_sha256=probe.sha256(inputs/'selection.jsonl'))
        self.write(inputs/'manifest.json',manifest)
        gate=threading.Event();mutex=threading.Lock();active=0;maximum=0;started=0
        original=fixture.FakeClient.generate_raw
        def generate(client,*args):
            nonlocal active,maximum,started
            with mutex:
                active+=1;started+=1;maximum=max(maximum,active);position=started
                if active==15:gate.set()
            if position<=15 and not gate.wait(5):raise AssertionError('Fifteen workers did not run concurrently')
            try:return original(client,*args)
            finally:
                with mutex:active-=1
        with patch.object(fixture.FakeClient,'generate_raw',generate):code,_=self.run_probe(wave_size=15)
        summary=self.summary()
        self.assertEqual(code,0);self.assertEqual(maximum,15)
        self.assertEqual([w['cases'] for w in summary['waves']],[15,5])
        self.assertEqual(summary['responses_received_new_run'],20)
        from datetime import datetime
        self.assertGreaterEqual(datetime.fromisoformat(summary['rows'][15]['started_at']),
            datetime.fromisoformat(summary['waves'][0]['finished_at']))
    def test_baseline_hash_change_is_not_silently_accepted(self):
        self.write(self.source/'summary.json',{'rows':[],'changed':True})
        with self.assertRaises(ValueError):self.run_probe(run=False)
    def test_configuration_change_rejected(self):
        self.run_probe()
        with self.assertRaises(ValueError):self.run_probe(delay_seconds=2)
    def test_stale_source_is_skipped_without_failing_remaining_cases(self):
        self.write(self.workspace/'request-0.json',{'role':'fixture','content':'changed'})
        code,_=self.run_probe()
        self.assertEqual(code,0)
        self.assertEqual(self.summary()['counts'],{'input_error':1,'technical_pass':5})


if __name__=='__main__':unittest.main()
