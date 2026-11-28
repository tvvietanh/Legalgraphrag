import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.format_experiment import parse_records, material, recover_fence
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel
from vnlegal.agents.remote_model import RemoteModelError


class FormatTests(unittest.TestCase):
    def test_parse_equivalent_records_with_escaped_control_characters(self):
        value=parse_records('CASE\tc1\nACTOR\ta1\tA\taccused\ts1\nEVENT\te1\ta1\t1\tlấy đồ\tđồ\t\ts1\nFEATURE\tcriminal_acts\tf1\tlấy\\nđồ\te1\ts1\nEND')
        self.assertEqual(value['features']['criminal_acts'][0]['text'],'lấy\nđồ')
        self.assertNotIn('time_as_written',value['events'][0])
        self.assertEqual(value['actors'][0]['evidence_ids'],['s1'])

    def test_incomplete_and_ambiguous_records_rejected(self):
        for raw in ('CASE\tc1','CASE\tc1\nEND\nWARNING\tlate',
                    'CASE\tc1\nCASE\tc2\nEND','CASE\tc1\nWARNING\tbad\\q\nEND'):
            with self.assertRaises(ValueError):parse_records(raw)

    def test_both_inputs_contain_same_text_without_hidden_transform(self):
        segments=[dict(segment_id='s1',paragraph_id='p1',previous_id=None,next_id=None,text='S ony lấy đồ.')]
        j=material('c1',segments,'rules','json','json')
        t=material('c1',segments,'rules','text','json')
        self.assertEqual(json.loads(j)['segments'][0]['text'],segments[0]['text'])
        self.assertIn(segments[0]['text'],t)
        self.assertEqual(recover_fence('```json\n{}\n```'),('{}','removed_outer_code_fence'))
        self.assertEqual(recover_fence('explanation\n{}'),(None,None))

    def test_raw_mode_does_not_quote_prompt_or_require_json_for_text(self):
        class Response:
            def read(self,*args):return json.dumps({'model':'fixture','usage':{'prompt_tokens':3,'completion_tokens':2,'total_tokens':5},'choices':[{'finish_reason':'stop','message':{'content':'not JSON'}}]}).encode()
            def __enter__(self):return self
            def __exit__(self,*args):pass
        with patch.dict('os.environ',{'XAI247_BASE_URL':'https://fixture.example/v1','XAI247_API_KEY':'fixture-secret'}),patch('vnlegal.agents.remote_model.build_opener') as factory:
            factory.return_value.open.return_value=Response()
            client=OpenAICompatibleJsonModel('fixture',allow_paid_api=True)
            self.assertEqual(client.generate_raw('role','literal input','text'),'not JSON')
            request=json.loads(factory.return_value.open.call_args.args[0].data)
            self.assertEqual(request['messages'][1]['content'],'literal input')
            self.assertNotIn('response_format',request)

    def test_invalid_accounting_preserves_content_without_echoing_key(self):
        class Response:
            def read(self,*args):return json.dumps({'model':'fixture','usage':{},'choices':[
                {'finish_reason':'stop','message':{'content':'fixture-secret'}}]}).encode()
            def __enter__(self):return self
            def __exit__(self,*args):pass
        with patch.dict('os.environ',{'XAI247_BASE_URL':'https://fixture.example/v1','XAI247_API_KEY':'fixture-secret'}),patch('vnlegal.agents.remote_model.build_opener') as factory:
            factory.return_value.open.return_value=Response()
            client=OpenAICompatibleJsonModel('fixture',allow_paid_api=True)
            with self.assertRaises(RemoteModelError):client.generate_raw('role','input','json')
            self.assertEqual(client.last_response_content,'[REDACTED]')
            self.assertNotIn('fixture-secret',client.last_response_envelope)


if __name__=='__main__':unittest.main()
