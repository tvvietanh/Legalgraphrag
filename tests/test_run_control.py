"""Safety regression tests use only synthetic payloads and isolated ledgers."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from vnlegal.run_control import ControlledModel
from vnlegal.token_budget import TokenLedger, BudgetError


class SyntheticClient:
    model_id = 'gpt-6.1-sol'; revision = None; is_test_double = True
    max_output_tokens = 32; warn_on_output_cap = True
    def __init__(self): self.usage = []; self.response_metadata = []; self.calls = 0
    def generate_json(self, role, payload):
        self.calls += 1
        self.usage.append(dict(prompt_tokens=10, completion_tokens=441, total_tokens=451))
        self.response_metadata.append(dict(cap_respected=False))
        return {'synthetic': True}


class RunControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        now = datetime.now(timezone.utc)
        self.auth = dict(reset_resume=(now-timedelta(hours=1)).isoformat(),
            deadline=(now+timedelta(hours=1)).isoformat(), paid_api_token_limit=10_000_000,
            model_id='gpt-6.1-sol', warn_on_output_cap=True, batch_max_cases=5,
            commit_local_only=True)
        self.checkpoint = dict(execution_authorized=True, benchmarks_run=False, main_merged=False)
        self.write()
        self.ledger = TokenLedger(self.root / 'token-ledger.sqlite3')
        self.client = SyntheticClient()
        self.model = ControlledModel(self.client, self.ledger, self.root / 'responses', self.root)
    def write(self):
        (self.root / 'authorization.json').write_text(json.dumps(self.auth))
        (self.root / 'checkpoint.json').write_text(json.dumps(self.checkpoint))
    def test_revocation_is_read_again_before_each_request(self):
        self.model.generate_json('synthetic', {'case': 1})
        self.checkpoint['execution_authorized'] = False; self.write()
        with self.assertRaises(BudgetError): self.model.generate_json('synthetic', {'case': 2})
        self.assertEqual(self.client.calls, 1)
        self.assertEqual(self.ledger.status()['accounted_tokens'], 451)
    def test_deadline_blocks_without_reservation(self):
        self.auth['deadline'] = (datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat(); self.write()
        with self.assertRaises(BudgetError): self.model.generate_json('synthetic', {})
        self.assertEqual(self.ledger.status()['accounted_tokens'], 0)
    def test_stop_blocks_without_reservation(self):
        (self.root / 'STOP').touch()
        with self.assertRaises(BudgetError): self.model.generate_json('synthetic', {})
        self.assertEqual(self.client.calls, 0)
    def test_other_ledger_refused(self):
        other = TokenLedger(self.root / 'wrong.sqlite3')
        with self.assertRaises(BudgetError):
            ControlledModel(self.client, other, self.root / 'responses', self.root)
    def test_cap_warning_persisted_and_accounted(self):
        self.model.generate_json('synthetic', {})
        response = json.loads(next((self.root / 'responses').glob('*.json')).read_text())
        self.assertFalse(response['response_metadata'][0]['cap_respected'])
        self.assertEqual(response['usage']['completion_tokens'], 441)
        self.assertEqual(self.ledger.status()['accounted_tokens'], 451)


if __name__ == '__main__': unittest.main()
