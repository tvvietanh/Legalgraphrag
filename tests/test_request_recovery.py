from pathlib import Path
import json
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.request_recovery import completed_response,provider_stop_reason
from vnlegal.token_budget import TokenLedger,BudgetError


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT);self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.folder=self.root/'response';self.folder.mkdir()
        self.cache=self.root/'id.json';self.usage={'prompt_tokens':3,'completion_tokens':2,'total_tokens':5}
    def envelope(self):
        return {'model':'fixture','usage':self.usage,'choices':[{'finish_reason':'stop','message':{'content':'{"fixture":true}'}}]}
    def test_complete_json_response_can_be_recovered(self):
        (self.folder/'raw-response.json').write_text(json.dumps(self.envelope()))
        value=completed_response(self.folder,self.cache,'fixture','id')
        self.assertEqual(value['usage']['total_tokens'],5);self.assertEqual(value['kind'],'json')
    def test_complete_sse_is_recovered_but_partial_stream_is_not(self):
        events=[{'model':'fixture','choices':[{'index':0,'delta':{'content':'{"fixture":true}'},'finish_reason':None}]},
                {'model':'fixture','choices':[{'index':0,'delta':{},'finish_reason':'stop'}]},
                {'model':'fixture','choices':[],'usage':self.usage}]
        wire=''.join('data: '+json.dumps(e)+'\n\n' for e in events)
        path=self.folder/'raw-response.sse';path.write_text(wire)
        self.assertIsNone(completed_response(self.folder,self.cache,'fixture','id'))
        path.write_text(wire+'data: [DONE]\n\n')
        self.assertEqual(completed_response(self.folder,self.cache,'fixture','id')['kind'],'sse')
    def test_wrong_model_or_inconsistent_usage_is_not_a_complete_response(self):
        envelope=self.envelope();path=self.folder/'raw-response.json'
        envelope['model']='different';path.write_text(json.dumps(envelope))
        self.assertIsNone(completed_response(self.folder,self.cache,'fixture','id'))
        envelope=self.envelope();envelope['usage']['total_tokens']=99;path.write_text(json.dumps(envelope))
        self.assertIsNone(completed_response(self.folder,self.cache,'fixture','id'))
    def test_cache_identity_must_match(self):
        cache={'request_id':'different','model_id':'fixture','revision':None,'usage':self.usage,
            'response':{'raw_content':'{}'},'response_metadata':[{'finish_reason':'stop'}]}
        self.cache.write_text(json.dumps(cache))
        self.assertIsNone(completed_response(self.folder,self.cache,'fixture','id'))
        cache['request_id']='id';self.cache.write_text(json.dumps(cache))
        self.assertEqual(completed_response(self.folder,self.cache,'fixture','id')['kind'],'cache')
    def test_only_explicit_quota_or_auth_errors_stop_provider_run(self):
        self.assertIsNone(provider_stop_reason({'status':429,'body_redacted':'{"error":{"code":"rate_limit_exceeded"}}'}))
        self.assertIsNone(provider_stop_reason({'status':502,'body_redacted':'error code:502'}))
        self.assertEqual(provider_stop_reason({'status':429,'body_redacted':'{"error":{"code":"insufficient_quota"}}'}),'provider_budget_exhausted')
        self.assertEqual(provider_stop_reason({'status':429,'body_redacted':'{"error":{"code":"pack_exhausted"}}'}),'provider_budget_exhausted')
        self.assertIsNone(provider_stop_reason({'status':429,'body_redacted':'{"error":{"code":"too_many_concurrent"}}'}))
        self.assertEqual(provider_stop_reason({'status':401}),'provider_authentication_required')
        self.assertEqual(provider_stop_reason({'status':402}),'provider_payment_required')
    def test_limit_change_preserves_history_holds_and_duplicate_guard(self):
        ledger=TokenLedger(self.root/'ledger',100)
        ledger.reserve('unknown','fixture',40);ledger.settle('unknown')
        result=ledger.change_limit(600,'user-approved total600')
        self.assertEqual(result['limit'],600);self.assertEqual(result['accounted_tokens'],40)
        self.assertEqual(result['remaining'],560)
        self.assertEqual(ledger.change_limit(600,'idempotent')['remaining'],560)
        with self.assertRaises(BudgetError):ledger.reserve('unknown','fixture',1)
        with self.assertRaises(BudgetError):ledger.change_limit(100,'do not lower')
        with self.assertRaises(BudgetError):ledger.change_limit(700,'')
        with ledger.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM budget_changes').fetchone()[0],1)
    def test_reconcile_only_valid_usage_and_preserve_unknown_without_evidence(self):
        ledger=TokenLedger(self.root/'ledger',100)
        ledger.reserve('id','fixture',40);ledger.settle('id')
        with self.assertRaises(BudgetError):ledger.reconcile_saved_response('id',{},'a'*64)
        self.assertEqual(ledger.status()['accounted_tokens'],40)
        ledger.reconcile_saved_response('id',self.usage,'a'*64)
        self.assertEqual(ledger.status()['accounted_tokens'],5)
        self.assertEqual(ledger.status()['requests'],{'succeeded':1})
        ledger.reconcile_saved_response('id',self.usage,'a'*64)
        with ledger.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM response_reconciliations').fetchone()[0],1)


if __name__=='__main__':unittest.main()
