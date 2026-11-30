from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.extraction_safety import SessionLimit,quality_gate,request_reservation


class SafetyTests(unittest.TestCase):
    def test_request_ceiling_stops_before_sixth_post(self):
        session=SessionLimit()
        for _ in range(5):session.record(100)
        self.assertEqual(session.stop_reason(100),'session_request_limit')
        with self.assertRaises(ValueError):session.record(100)
        self.assertEqual(session.requests,5)

    def test_token_ceiling_retains_full_reservations(self):
        session=SessionLimit(max_reserved_tokens=100)
        session.record(60)
        self.assertEqual(session.stop_reason(41),'session_token_reservation_limit')
        session.record(40)
        self.assertEqual(session.reserved_tokens,100)

    def test_nonpositive_limits_rejected(self):
        for args in [(0,100),(5,0),(-1,100)]:
            with self.assertRaises(ValueError):SessionLimit(*args)

    def test_quality_window_ignores_blocked_and_uncertain(self):
        rows=[{'status':s} for s in ['validation_failed']*3+['technical_pass']*2]
        self.assertTrue(quality_gate(rows+[{'status':'request_uncertain'},{'status':'input_blocked'}])['blocked'])
        self.assertFalse(quality_gate(rows[1:])['blocked'])
        self.assertFalse(quality_gate(rows+[{'status':'technical_pass'}])['blocked'])

    def test_parse_failure_counts_toward_quality_gate(self):
        rows=[{'status':s} for s in ['parse_failed']*3+['technical_pass']*2]
        self.assertTrue(quality_gate(rows)['blocked'])

    def test_reservation_counts_utf8_and_output(self):
        import json
        payload={'content':'Tiếng Việt'}
        expected=len(json.dumps(payload,ensure_ascii=False,sort_keys=True,allow_nan=False).encode())+len('role'.encode())+4096+100
        self.assertEqual(request_reservation('role',payload,100),expected)


if __name__=='__main__':unittest.main()
