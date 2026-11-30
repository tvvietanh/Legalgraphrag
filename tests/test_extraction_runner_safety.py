"""Exercise real runner control flow with synthetic files and no network client."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('extraction_runner',ROOT/'scripts/run-extraction-500.py')
runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)


class Client:
    calls=0
    stream=False
    last_failure=None
    def __init__(self,*args,**kwargs):
        self.usage=[];self.response_metadata=[];self.transport_metadata={};self.calls_started=0


class BudgetedFixture:
    def __init__(self,adapter,*args):self.client=adapter.client
    def generate_json(self,*args):
        Client.calls+=1;self.client.calls_started=1
        self.client.usage=[{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}]
        self.client.response_metadata=[{'finish_reason':'stop'}]
        return {'raw_content':'{}'}


class RunnerSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT);self.addCleanup(self.tmp.cleanup)
        self.workspace=Path(self.tmp.name);self.out=self.workspace/'data/runs/kb-extraction-500-v001'
        self.out.mkdir(parents=True)
        for name in ['responses','batches']:(self.out/name).mkdir()
        self.write(self.workspace/'request.json',{'role':'fixture','content':'synthetic'})
        self.write(self.workspace/'source-map.json',{'bundle':{}})
        (self.workspace/'source.txt').write_text('synthetic')
        rows=[{'case_id':f'fixture:{i}','batch':i//5+1,'status':'ready','request':'request.json',
            'request_sha256':runner.sha256(self.workspace/'request.json'),
            'source_map_sha256':runner.sha256(self.workspace/'source-map.json'),
            'source':{'uri':'source.txt','sha256':runner.sha256(self.workspace/'source.txt')}} for i in range(500)]
        (self.out/'selection.jsonl').write_text('\n'.join(map(json.dumps,rows)))
        self.write(self.out/'manifest.json',{'model':'fixture','ledger':'ledger.sqlite',
            'selection_sha256':runner.sha256(self.out/'selection.jsonl')})
        self.write(self.out/'checkpoint.json',{'status':'paused_at_batch_boundary','post_attempts':0,'first_batch_audited':True})
        Client.calls=0

    def write(self,path,value):path.write_text(json.dumps(value))

    def run_fixture(self,*args,failed=False):
        validation={'status':'validation_failed' if failed else 'technical_pass','flags':[]}
        with patch.object(sys,'argv',['runner','--workspace',str(self.workspace),'--run','--through','10',*args]), \
             patch.object(runner,'configured_credentials',return_value=contextlib.nullcontext()) as credentials, \
             patch.object(runner,'health_check',return_value={'ok':True}), \
             patch.object(runner,'OpenAICompatibleJsonModel',Client), \
             patch.object(runner,'BudgetedModel',BudgetedFixture), \
             patch.object(runner,'quality',return_value=validation),contextlib.redirect_stdout(io.StringIO()):
            code=runner.main()
        return code,json.loads((self.out/'summary.json').read_text()),credentials.call_count

    def test_default_stops_after_five_requests(self):
        code,summary,_=self.run_fixture()
        self.assertEqual(code,0);self.assertEqual(Client.calls,5)
        self.assertEqual(summary['pause_reason'],'session_request_limit')

    def test_token_limit_blocks_before_client(self):
        code,summary,_=self.run_fixture('--max-session-tokens','1')
        self.assertEqual(code,0);self.assertEqual(Client.calls,0)
        self.assertEqual(summary['pause_reason'],'session_token_reservation_limit')

    def test_bad_quality_stops_before_sixth_even_with_larger_request_limit(self):
        code,summary,_=self.run_fixture('--max-new-requests','10',failed=True)
        self.assertEqual(code,2);self.assertEqual(Client.calls,5)
        self.assertEqual(summary['status'],'paused_quality_review')

    def test_historical_quality_gate_blocks_before_credentials(self):
        self.write(self.out/'summary.json',{'status':'paused_at_batch_boundary',
            'rows':[{'case_id':f'fixture:{i}','batch':1,'status':'validation_failed','usage':[]} for i in range(5)]})
        code,summary,credentials=self.run_fixture()
        self.assertEqual(code,2);self.assertEqual(Client.calls,0);self.assertEqual(credentials,0)
        self.assertEqual(summary['status'],'paused_quality_review')

    def test_transport_failure_never_sends_second_request(self):
        def reject(budgeted,*args):
            Client.calls+=1;budgeted.client.calls_started=1
            raise runner.RemoteModelError('Remote generation rejected: HTTP_502')
        with patch.object(BudgetedFixture,'generate_json',reject):
            code,summary,_=self.run_fixture()
        self.assertEqual(code,2);self.assertEqual(Client.calls,1)
        self.assertEqual(summary['status'],'stopped_requires_reconciliation')
        self.assertEqual(summary['counts'],{'request_uncertain':1})


if __name__=='__main__':unittest.main()
