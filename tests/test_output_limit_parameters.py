import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel,RemoteModelError
from test_remote_model import Response,envelope


class LimitTests(unittest.TestCase):
    def test_explicit_legacy_parameter_does_not_send_both(self):
        client=OpenAICompatibleJsonModel('fixture-model',allow_paid_api=True,
                output_limit_parameter='max_tokens',max_output_tokens=32)
        with patch.dict('os.environ',{'XAI247_BASE_URL':'https://fixture.example/v1','XAI247_API_KEY':'fixture-secret'}), \
             patch('vnlegal.agents.remote_model.build_opener') as factory:
            factory.return_value.open.return_value=Response(envelope())
            client.generate_json('fixture',{})
            body=json.loads(factory.return_value.open.call_args.args[0].data)
            self.assertEqual(body['max_tokens'],32);self.assertNotIn('max_completion_tokens',body)
    def test_cap_mismatch_still_rejected_and_metadata_available(self):
        client=OpenAICompatibleJsonModel('fixture-model',allow_paid_api=True,
                output_limit_parameter='max_tokens',max_output_tokens=1)
        with patch.dict('os.environ',{'XAI247_BASE_URL':'https://fixture.example/v1','XAI247_API_KEY':'fixture-secret'}), \
             patch('vnlegal.agents.remote_model.build_opener') as factory:
            factory.return_value.open.return_value=Response(envelope())
            with self.assertRaises(RemoteModelError):client.generate_json('fixture',{})
        self.assertFalse(client.response_metadata[-1]['cap_respected'])
        self.assertTrue(client.halted)
    def test_unknown_parameter_rejected(self):
        with self.assertRaises(ValueError):OpenAICompatibleJsonModel('fixture',output_limit_parameter='anything')


if __name__=='__main__':unittest.main()
