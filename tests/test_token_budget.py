from pathlib import Path
import sys
import tempfile
import unittest
import hashlib
import json
import sqlite3

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.token_budget import TokenLedger,BudgetedModel,BudgetError


class Client:
    model_id='fixture';revision='fixture';is_test_double=True;max_output_tokens=10
    def __init__(self):self.usage=[];self.calls=0
    def generate_json(self,role,payload):
        self.calls+=1
        self.usage.append({'prompt_tokens':10,'completion_tokens':5,'total_tokens':15})
        return {'fixture':True}


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
    def test_reservations_persist_and_never_duplicate(self):
        path=self.root/'ledger';a=TokenLedger(path,100);a.reserve('a','fixture',60)
        b=TokenLedger(path,100)
        with self.assertRaises(BudgetError):b.reserve('b','fixture',50)
        with self.assertRaises(BudgetError):b.reserve('a','fixture',1)
        self.assertEqual(b.status()['accounted_tokens'],60)
    def test_success_releases_unused_hold(self):
        a=TokenLedger(self.root/'ledger',100);a.reserve('a','fixture',60)
        a.settle('a',{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},True)
        self.assertEqual(a.status()['remaining'],85)
    def test_unknown_retains_hold(self):
        a=TokenLedger(self.root/'ledger',100);a.reserve('a','fixture',60);a.settle('a')
        self.assertEqual(a.status()['accounted_tokens'],60)
        self.assertEqual(a.status()['requests'],{'uncertain':1})
    def test_budget_changes_rejected(self):
        TokenLedger(self.root/'ledger',100)
        with self.assertRaises(BudgetError):TokenLedger(self.root/'ledger',200)
    def test_over_reservation_usage_remains_accounted(self):
        a=TokenLedger(self.root/'ledger',100);a.reserve('a','fixture',10)
        with self.assertRaises(BudgetError):
            a.settle('a',{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},True)
        self.assertEqual(a.status()['accounted_tokens'],15)
    def test_transport_cached_once_and_no_repeat(self):
        client=Client();a=TokenLedger(self.root/'ledger',10000)
        model=BudgetedModel(client,a,self.root/'responses')
        self.assertEqual(model.generate_json('fixture',{'synthetic':1}),{'fixture':True})
        with self.assertRaises(BudgetError):model.generate_json('fixture',{'synthetic':1})
        self.assertEqual(client.calls,1)
        self.assertEqual(a.status()['accounted_tokens'],15)
    def test_failure_cannot_trigger_automatic_retry(self):
        class Broken(Client):
            def generate_json(self,role,payload):raise TimeoutError()
        client=Broken();a=TokenLedger(self.root/'ledger',10000)
        model=BudgetedModel(client,a,self.root/'responses')
        with self.assertRaises(TimeoutError):model.generate_json('fixture',{})
        with self.assertRaises(BudgetError):model.generate_json('fixture',{})
        self.assertEqual(a.status()['requests'],{'uncertain':1})
    def test_default_parameter_preserves_historical_request_id(self):
        client=Client();ledger=TokenLedger(self.root/'ledger',10000)
        model=BudgetedModel(client,ledger,self.root/'responses')
        model.generate_json('fixture',{'synthetic':1})
        identity={'role':'fixture','model':'fixture','revision':'fixture',
                  'payload':{'synthetic':1},'output_cap':10}
        expected=hashlib.sha256(json.dumps(identity,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()).hexdigest()
        with ledger.connect() as db:actual=db.execute('SELECT id FROM requests').fetchone()[0]
        self.assertEqual(actual,expected)
    def test_explicit_parameter_variants_have_different_ids(self):
        ledger=TokenLedger(self.root/'ledger',10000)
        for parameter in ['max_completion_tokens','max_tokens']:
            client=Client();client.output_limit_parameter=parameter
            BudgetedModel(client,ledger,self.root/'responses').generate_json('fixture',{})
        self.assertEqual(ledger.status()['requests'],{'succeeded':2})

    def test_connection_closes_after_transaction_context(self):
        ledger=TokenLedger(self.root/'ledger',100)
        with ledger.connect() as db:self.assertEqual(db.execute('SELECT 1').fetchone(),(1,))
        with self.assertRaises(sqlite3.ProgrammingError):db.execute('SELECT 1')

    def test_failed_transaction_rolls_back_and_releases_connection(self):
        ledger=TokenLedger(self.root/'ledger',100)
        with self.assertRaises(ValueError):
            with ledger.connect() as db:
                db.execute('INSERT INTO requests VALUES (?,?,?,?,?,?)',('temporary','fixture',1,1,'reserved','synthetic'))
                raise ValueError('fixture rollback')
        ledger.reserve('temporary','fixture',1)
        self.assertEqual(ledger.status()['accounted_tokens'],1)


if __name__=='__main__':unittest.main()
