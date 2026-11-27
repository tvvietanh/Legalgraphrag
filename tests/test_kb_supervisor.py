from datetime import datetime
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('kb_supervisor',ROOT/'scripts/kb-supervisor.py')
s=importlib.util.module_from_spec(spec);spec.loader.exec_module(s)


class SupervisorTests(unittest.TestCase):
    def test_schedule_uses_vietnam_timezone(self):
        now=datetime(2026,11,27,22,0,tzinfo=ZoneInfo('Asia/Ho_Chi_Minh'))
        self.assertEqual(s.next_reset(now).isoformat(),'2026-11-27T23:13:00+07:00')
    def test_past_schedule_does_not_run_in_past(self):
        now=datetime(2026,11,27,23,14,tzinfo=ZoneInfo('Asia/Ho_Chi_Minh'))
        self.assertEqual(s.next_reset(now).day,28)
    def test_quota_after_advertised_reset_retries_in_thirty_minutes(self):
        now=datetime(2026,11,27,23,14,tzinfo=ZoneInfo('Asia/Ho_Chi_Minh'))
        self.assertEqual(s.quota_retry_epoch(now)-now.timestamp(),1800)
    def test_quota_is_distinct_from_ordinary_http_failure(self):
        self.assertTrue(s.quota_error('usage_limit_reached'))
        self.assertFalse(s.quota_error('HTTP 429'))
        self.assertFalse(s.quota_error('HTTP 403 access denied'))
    def test_command_avoids_existing_writer_and_preserves_sandbox(self):
        cmd=s.command('fixture-session',Path('schema'),Path('/workspace/data/runs/kb-autonomous-v001/output'))
        self.assertNotIn('resume',cmd);self.assertNotIn('fixture-session',cmd)
        self.assertIn('--add-dir',cmd);self.assertIn('/workspace',cmd)
        self.assertIn('workspace-write',cmd)
        self.assertFalse(any('bypass' in arg or 'danger-full' in arg for arg in cmd))
    def test_claim_of_completion_is_not_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(s.completion_evidence(Path(tmp),{'status':'complete'}))
    def test_clean_preserves_data_and_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);run=root/'data/runs/kb-autonomous-v001';run.mkdir(parents=True)
            for name in ['STOP','supervisor.json','token-ledger.sqlite3','response.json']:
                (run/name).write_text('fixture')
            with patch('sys.argv',['kb-supervisor.py','clean','--workspace',str(root)]):s.main()
            self.assertFalse((run/'STOP').exists());self.assertFalse((run/'supervisor.json').exists())
            self.assertTrue((run/'token-ledger.sqlite3').exists());self.assertTrue((run/'response.json').exists())


if __name__=='__main__':unittest.main()
