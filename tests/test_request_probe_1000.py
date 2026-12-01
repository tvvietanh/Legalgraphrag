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
    def test_rolling_refills_before_slowest_request_finishes_and_resumes_without_duplicates(self):
        from datetime import datetime
        release=threading.Event();mutex=threading.Lock();active=0;maximum=0
        original=probe.process_case
        def process(entry,*args):
            nonlocal active,maximum
            with mutex:active+=1;maximum=max(maximum,active)
            try:
                if entry['case_id']=='fixture:0':
                    if not release.wait(3):raise AssertionError('Slot was not refilled while slow request ran')
                if entry['case_id']=='fixture:2':release.set()
                return original(entry,*args)
            finally:
                with mutex:active-=1
        with patch.object(probe,'process_case',process):
            code,_=self.run_probe(scheduling='rolling',wave_size=2,delay_seconds=.02)
        self.assertEqual(code,0);self.assertLessEqual(maximum,2)
        rows=self.summary()['rows'];self.assertEqual(len(rows),6)
        self.assertLess(datetime.fromisoformat(rows[2]['started_at']),datetime.fromisoformat(rows[0]['finished_at']))
        self.assertGreaterEqual((datetime.fromisoformat(rows[2]['started_at'])-datetime.fromisoformat(rows[1]['finished_at'])).total_seconds(),.019)
        calls=fixture.FakeClient.calls
        self.run_probe(scheduling='rolling',wave_size=2,delay_seconds=.02)
        self.assertEqual(fixture.FakeClient.calls,calls)

    def test_rolling_honors_retry_after_before_refilling(self):
        from datetime import datetime
        original=fixture.FakeClient.generate_raw;first=True
        def generate(client,*args):
            nonlocal first
            if first:
                first=False;fixture.FakeClient.calls+=1;client.calls_started+=1
                client.last_failure={'http_status':429,'response_headers':{'retry_after_seconds':.05}}
                client.last_http_error={'status':429,'body_redacted':'{"error":{"code":"too_many_concurrent"}}'}
                raise probe.RemoteModelError('fixture throttle')
            return original(client,*args)
        with patch.object(fixture.FakeClient,'generate_raw',generate):
            code,_=self.run_probe(scheduling='rolling',wave_size=1)
        self.assertEqual(code,0);rows=self.summary()['rows']
        self.assertGreaterEqual((datetime.fromisoformat(rows[1]['started_at'])-datetime.fromisoformat(rows[0]['finished_at'])).total_seconds(),.049)
        self.assertEqual(fixture.FakeClient.calls,6)

    def test_rolling_stop_drains_active_requests_without_new_admissions(self):
        original=probe.process_case
        def process(entry,*args):
            self.write(self.run_dir/'stop-requested.json',{'reason':'fixture'})
            return original(entry,*args)
        with patch.object(probe,'process_case',process):code,_=self.run_probe(scheduling='rolling',wave_size=2)
        self.assertEqual(code,2);self.assertEqual(self.summary()['status'],'operator_stopped')
        self.assertLessEqual(len(self.summary()['rows']),2)
        self.assertEqual(self.summary()['in_flight_or_interrupted'],0)

    def test_rolling_counts_submitted_but_not_yet_reserved_requests_against_budget(self):
        import time
        original=probe.process_case;done=threading.Event();started=0
        def process(entry,*args):
            nonlocal started
            started+=1
            if started==1:time.sleep(.1)
            elif started==2:self.assertTrue(done.is_set())
            result=original(entry,*args);done.set();return result
        _,_,reservation=probe.common.fingerprint('fixture',probe.common.read(self.workspace/'request-0.json'))
        with patch.object(probe,'process_case',process):
            code,_=self.run_probe(scheduling='rolling',wave_size=2,max_accounted_tokens=reservation+12)
        self.assertEqual(code,0);self.assertEqual(len(self.summary()['rows']),6)
    def test_rolling_provider_quota_drains_without_refilling(self):
        def reject(client,*args):
            fixture.FakeClient.calls+=1;client.calls_started+=1
            client.last_http_error={'status':429,'body_redacted':'{"error":{"code":"pack_exhausted"}}'}
            raise probe.RemoteModelError('fixture exhausted key')
        with patch.object(fixture.FakeClient,'generate_raw',reject):
            code,_=self.run_probe(scheduling='rolling',wave_size=2)
        self.assertEqual(code,2)
        self.assertEqual(self.summary()['status'],'provider_budget_exhausted')
        self.assertLessEqual(fixture.FakeClient.calls,2)
        self.assertEqual(self.summary()['in_flight_or_interrupted'],0)

    def test_case_cap_clips_a_large_wave_and_resumes_without_duplicates(self):
        code,_=self.run_probe(wave_size=10,max_new_cases=2)
        self.assertEqual(code,0)
        self.assertEqual(self.summary()['status'],'case_limit_reached')
        self.assertEqual(len(self.summary()['rows']),2)
        self.assertEqual(fixture.FakeClient.calls,2)
        first_ids={r['case_id'] for r in self.summary()['rows']}
        code,_=self.run_probe(wave_size=10,max_new_cases=1)
        self.assertEqual(code,0)
        self.assertEqual(len(self.summary()['rows']),3)
        self.assertEqual(fixture.FakeClient.calls,3)
        self.assertTrue(first_ids <= {r['case_id'] for r in self.summary()['rows']})
    def test_zero_new_case_cap_does_not_load_credentials_or_post(self):
        code,credentials=self.run_probe(max_new_cases=0)
        self.assertEqual(code,0)
        self.assertEqual(credentials,0)
        self.assertEqual(fixture.FakeClient.calls,0)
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
