import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.agents.remote_model import APPLICATION_USER_AGENT,OpenAICompatibleJsonModel,list_remote_models


class Response:
    def __init__(self,body):self.body=json.dumps(body).encode()
    def read(self,*args):return self.body
    def __enter__(self):return self
    def __exit__(self,*args):pass


class HttpIdentityTests(unittest.TestCase):
    def request(self,body,invoke):
        with patch.dict('os.environ',{'XAI247_BASE_URL':'https://fixture.example/v1',
                                     'XAI247_API_KEY':'fixture-secret'}), \
             patch('vnlegal.agents.remote_model.build_opener') as factory:
            factory.return_value.open.return_value=Response(body)
            invoke()
            request=factory.return_value.open.call_args.args[0]
            self.assertEqual(request.get_header('User-agent'),APPLICATION_USER_AGENT)
            self.assertEqual(request.get_header('Authorization'),'Bearer fixture-secret')
            self.assertNotIn('Mozilla',APPLICATION_USER_AGENT)
    def test_catalog_identifies_real_application(self):
        self.request({'data':[]},lambda:list_remote_models({}))
    def test_generation_uses_same_application_identity(self):
        body={'model':'fixture','usage':{'prompt_tokens':3,'completion_tokens':2,'total_tokens':5},
              'choices':[{'finish_reason':'stop','message':{'content':'{"fixture":true}'}}]}
        self.request(body,lambda:OpenAICompatibleJsonModel('fixture',allow_paid_api=True).generate_json('fixture',{}))


if __name__=='__main__':unittest.main()
