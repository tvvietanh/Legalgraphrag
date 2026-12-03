import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from vnlegal.rental_benchmark import Budget, RentalModel, RentalStop, atomic, remote_guard, make_report, consistent_judgment_schema


class RentalSafetyTests(unittest.TestCase):
    def test_contradictory_judge_flags_are_rejected_by_output_schema(self):
        from jsonschema import validate, ValidationError
        from vnlegal.research_metrics import judgment_schema
        schema=consistent_judgment_schema(judgment_schema([{'text':'synthetic','citations':['c1']}],1))
        claim={'context':'contradicted','reference':'contradicted','reference_ids':[0],
            'citation_supported':True,'premises_supported':False,'citation_verdicts':{'c1':True}}
        with self.assertRaises(ValidationError):validate({'verdicts':{'claim_0':claim}},schema)
        claim.update(citation_supported=False,citation_verdicts={'c1':False})
        validate({'verdicts':{'claim_0':claim}},schema)
    def test_personal_windows_host_rejected_before_gpu_or_model_access(self):
        with patch('vnlegal.rental_benchmark.platform.system',return_value='Windows'), patch('vnlegal.rental_benchmark.subprocess.check_output') as gpu:
            with self.assertRaises(RuntimeError):remote_guard({'hostname':'rented-gpu'})
            gpu.assert_not_called()

    def test_stale_sync_and_deadline_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            heartbeat=Path(d)/'heartbeat.json'
            with self.assertRaises(RentalStop):Budget(time.time()+86400,heartbeat).check()
            heartbeat.write_text('{}')
            Budget(time.time()+86400,heartbeat).check()
            with self.assertRaises(RentalStop):Budget(time.time()+1100,heartbeat).check()

    def model(self,d):
        cfg={'url':'http://127.0.0.1:11435','model':'qwen3:4b','token_caps':{'source_qa':1024},'num_ctx':8192}
        return RentalModel(d,cfg,'pinned',SimpleNamespace(encode=lambda _:SimpleNamespace(ids=[1,2])),Budget(time.time()+86400,smoke=True),'synthetic-query',threading.Semaphore(2))

    def test_exact_replay_does_not_post_again_and_tampering_fails(self):
        with tempfile.TemporaryDirectory() as d:
            model=self.model(d);calls=[]
            def api(route,body=None):
                if route=='tags':return {'models':[{'name':'qwen3:4b','digest':'pinned'}]}
                calls.append(body);return {'done':True,'done_reason':'stop','prompt_eval_count':2,'eval_count':3,'message':{'content':'{"ok":true}'}}
            model.api=api
            schema={'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok']}
            self.assertEqual(model.generate('source_qa',{'question':'synthetic'},schema),{'ok':True})
            self.assertEqual(model.generate('source_qa',{'question':'synthetic'},schema),{'ok':True})
            self.assertEqual(len(calls),1);self.assertEqual(model.replays,1)
            raw=next(Path(d).glob('*/raw.json'));raw.write_text('{}')
            with self.assertRaises(ValueError):model.generate('source_qa',{'question':'synthetic'},schema)

    def test_uncertain_request_is_not_retried(self):
        with tempfile.TemporaryDirectory() as d:
            model=self.model(d);calls=[]
            def api(route,body=None):
                if route=='tags':return {'models':[{'name':'qwen3:4b','digest':'pinned'}]}
                calls.append(body);raise TimeoutError('synthetic transport failure')
            model.api=api
            with self.assertRaises(TimeoutError):model.generate('source_qa',{}, {'type':'object'})
            with self.assertRaisesRegex(ValueError,'Uncertain'):model.generate('source_qa',{}, {'type':'object'})
            self.assertEqual(len(calls),1)
            self.assertEqual(len(list(Path(d).glob('*/request.json'))),1)

    def test_frozen_artifact_does_not_change(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'frozen.json';atomic(p,{'v':1},frozen=True)
            atomic(p,{'v':1},frozen=True)
            with self.assertRaises(ValueError):atomic(p,{'v':2},frozen=True)
            self.assertEqual(json.loads(p.read_text()),{'v':1})

    def test_three_system_report_and_paired_denominator(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            for i,variant in enumerate(['vector','naive-graph','legalgraphrag']):
                atomic(folder/'results'/(variant+'.json'),dict(query_id='synthetic',variant=variant,cohort='train_dev',
                    status='completed',judge_status='completed',answer_seconds=1.,judge_seconds=1.,
                    metrics={'article_recall@5':(i+1)/10}))
            config={'seed':20261203,'bootstrap_samples':100}
            with patch('vnlegal.rental_report.render'):
                report=make_report(folder,config,3)
            self.assertEqual(report['status'],'completed')
            ci=report['paired_bootstrap_ci95']['all']['legalgraphrag_minus_vector']['article_recall@5']
            self.assertEqual(ci['n'],1);self.assertAlmostEqual(ci['mean'],.2)


if __name__=='__main__':unittest.main()
