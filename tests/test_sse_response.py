import json
from io import BytesIO
from pathlib import Path
import sys
import unittest
import importlib.util
import tempfile
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.sse_response import assemble_sse
from vnlegal.agents.remote_model import strict_json,OpenAICompatibleJsonModel,RemoteModelError


def wire(usage=True,done=True,finish='stop'):
    values=[{'model':'fixture','choices':[{'index':0,'delta':{'content':'{"ok":'},'finish_reason':None}]},
            {'model':'fixture','choices':[{'index':0,'delta':{'content':'true}'},'finish_reason':finish}]}]
    if usage:values.append({'model':'fixture','choices':[],'usage':{'prompt_tokens':3,'completion_tokens':2,'total_tokens':5}})
    return (': keepalive\n\n'+''.join('data: '+json.dumps(v)+'\n\n' for v in values)+('data: [DONE]\n\n' if done else '')).encode()


class Response(BytesIO):
    headers={'content-type':'text/event-stream'}


class SseTests(unittest.TestCase):
    def test_complete_stream_reconstructs_original_json_and_usage(self):
        observed=[];v=assemble_sse(BytesIO(wire()),strict_json,lambda *args:observed.append(args))
        self.assertEqual(strict_json(v['choices'][0]['message']['content']),{'ok':True})
        self.assertEqual(v['usage']['total_tokens'],5);self.assertIn('[DONE]',observed[-1][0])

    def test_incomplete_stream_is_not_accepted_as_a_full_response(self):
        with self.assertRaises(ValueError):assemble_sse(BytesIO(wire(done=False)),strict_json,lambda *args:None)

    def test_changed_model_and_oversized_line_are_rejected(self):
        for raw in [wire().replace(b'"model": "fixture"',b'"model": "other"',1),b'data: '+b'x'*65536+b'\n']:
            with self.assertRaises(ValueError):assemble_sse(BytesIO(raw),strict_json,lambda *args:None)

    def test_client_streams_usage_without_automatic_extra_request(self):
        with patch.dict('os.environ',{'XAI247_BASE_URL':'https://fixture.example/v1','XAI247_API_KEY':'fixture-secret'}),patch('vnlegal.agents.remote_model.build_opener') as factory:
            factory.return_value.open.return_value=Response(wire())
            client=OpenAICompatibleJsonModel('fixture',allow_paid_api=True,stream=True)
            self.assertEqual(client.generate_json('role',{}),{'ok':True})
            request=json.loads(factory.return_value.open.call_args.args[0].data)
            self.assertTrue(request['stream']);self.assertTrue(request['stream_options']['include_usage'])
            self.assertEqual(client.usage[0]['total_tokens'],5);self.assertEqual(factory.return_value.open.call_count,1)
            self.assertIn('[DONE]',client.last_response_envelope);self.assertEqual(client.transport_metadata['wire_format'],'sse')

    def test_raw_adapter_persists_stream_prefix_without_duplicate_appends(self):
        root=Path(__file__).resolve().parents[1]
        spec=importlib.util.spec_from_file_location('sse_runner_fixture',root/'scripts/run-extraction-500.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            folder=Path(directory)
            class Client:stream=True
            client=Client();adapter=module.RawAdapter(client,folder)
            adapter.persist_stream('data: a\n','a');adapter.persist_stream('data: a\n','a')
            adapter.persist_stream('data: a\ndata: b\n','ab')
            self.assertEqual((folder/'raw-content.txt').read_text(),'ab')
            self.assertEqual((folder/'raw-response.sse').read_text(),'data: a\ndata: b\n')
            adapter.persist_stream('[REDACTED]','[REDACTED]')
            self.assertEqual((folder/'raw-content.txt').read_text(),'[REDACTED]')

    def test_provider_ignoring_stream_is_recorded_without_resending(self):
        class JsonResponse(Response):headers={'content-type':'application/json'}
        payload={'model':'fixture','usage':{'prompt_tokens':3,'completion_tokens':2,'total_tokens':5},
                 'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}]}
        with patch.dict('os.environ',{'XAI247_BASE_URL':'https://fixture.example/v1','XAI247_API_KEY':'fixture-secret'}),patch('vnlegal.agents.remote_model.build_opener') as factory:
            factory.return_value.open.return_value=JsonResponse(json.dumps(payload).encode())
            client=OpenAICompatibleJsonModel('fixture',allow_paid_api=True,stream=True)
            self.assertEqual(client.generate_json('role',{}),{'ok':True})
            self.assertEqual(client.transport_metadata['wire_format'],'json_nonstream_fallback')
            self.assertEqual(factory.return_value.open.call_count,1)

    def test_missing_stream_usage_fails_closed_and_preserves_raw(self):
        with patch.dict('os.environ',{'XAI247_BASE_URL':'https://fixture.example/v1','XAI247_API_KEY':'fixture-secret'}),patch('vnlegal.agents.remote_model.build_opener') as factory:
            factory.return_value.open.return_value=Response(wire(usage=False))
            client=OpenAICompatibleJsonModel('fixture',allow_paid_api=True,stream=True)
            with self.assertRaises(RemoteModelError):client.generate_json('role',{})
            self.assertIn('[DONE]',client.last_response_envelope)
            self.assertEqual(client.last_failure['phase'],'validate_usage');self.assertEqual(client.usage,[])


if __name__=='__main__':unittest.main()
