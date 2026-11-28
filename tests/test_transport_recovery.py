from pathlib import Path
import json
import socket
import ssl
import sys
import unittest
from unittest.mock import patch,Mock
from urllib.error import URLError,HTTPError
from io import BytesIO
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.remote_failures import failure_details,response_headers
from vnlegal.ipv4_transport import connect_ipv4,IPv4HTTPSConnection
from vnlegal.batch_recovery import resume_plan,audit_covers_first_batch
from vnlegal.api_health import health_check
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel,RemoteModelError


class TransportRecoveryTests(unittest.TestCase):
    def test_errors_are_distinguished_without_logging_arbitrary_reason(self):
        cases=[(URLError(socket.gaierror(-2,'fixture-secret')),'dns_error'),
            (URLError(ssl.SSLCertVerificationError(1,'fixture-secret')),'tls_certificate_error'),
            (URLError(TimeoutError('fixture-secret')),'timeout'),
            (HTTPError('https://fixture-secret',503,'fixture-secret',{},BytesIO()),'http_service')]
        for exc,category in cases:
            value=failure_details(exc,'opening');self.assertEqual(value['category'],category)
            self.assertNotIn('fixture-secret',json.dumps(value));self.assertFalse(value['automatic_post_retry'])

    def test_ipv4_connection_does_not_change_host_or_disable_tls(self):
        conn=IPv4HTTPSConnection('fixture.example',timeout=5)
        self.assertEqual(conn.host,'fixture.example');self.assertTrue(conn._context.check_hostname)
        self.assertEqual(conn._context.verify_mode,ssl.CERT_REQUIRED)
        sock=Mock()
        with patch('vnlegal.ipv4_transport.socket.getaddrinfo',return_value=[(socket.AF_INET,socket.SOCK_STREAM,6,'',('192.0.2.1',443))]) as dns,patch('vnlegal.ipv4_transport.socket.socket',return_value=sock):
            self.assertIs(connect_ipv4(('fixture.example',443),5),sock)
            dns.assert_called_once_with('fixture.example',443,socket.AF_INET,socket.SOCK_STREAM)
            sock.settimeout.assert_called_once_with(5);sock.connect.assert_called_once_with(('192.0.2.1',443))

    def test_failed_socket_is_closed_before_next_address(self):
        first=Mock();second=Mock();first.connect.side_effect=ConnectionRefusedError()
        rows=[(socket.AF_INET,socket.SOCK_STREAM,6,'',(ip,443)) for ip in ['192.0.2.1','192.0.2.2']]
        with patch('vnlegal.ipv4_transport.socket.getaddrinfo',return_value=rows),patch('vnlegal.ipv4_transport.socket.socket',side_effect=[first,second]):
            self.assertIs(connect_ipv4(('fixture.example',443),5),second);first.close.assert_called_once()

    def test_resume_keeps_uncertain_and_completed_cases_and_refuses_saved_response(self):
        summary={'status':'stopped_requires_reconciliation','stop_reason':'Remote generation rejected: URLError',
                 'rows':[{'case_id':'done','status':'technical_pass'},{'case_id':'unknown','status':'request_uncertain'}]}
        plan=resume_plan(summary);self.assertEqual(plan['skip_case_ids'],['unknown'])
        self.assertEqual(plan['completed_case_ids'],['done','unknown']);self.assertTrue(plan['preserve_ledger_holds'])
        self.assertFalse(plan['resend_allowed'])
        with self.assertRaises(ValueError):resume_plan(summary,{'unknown'})
        summary['stop_reason']='Remote generation rejected: Provider token accounting or output cap mismatch'
        with self.assertRaises(ValueError):resume_plan(summary)

    def test_audit_cannot_hide_missing_cases_or_claim_uncertain_reviewed(self):
        rows=[{'case_id':'a','status':'technical_pass'},{'case_id':'b','status':'request_uncertain'}]
        audit={'status':'passed_with_limitations','audited_case_ids':['a'],'skipped_uncertain_case_ids':['b']}
        self.assertTrue(audit_covers_first_batch(audit,['a','b'],rows))
        self.assertFalse(audit_covers_first_batch(audit,['a','b','c'],rows))
        self.assertFalse(audit_covers_first_batch({'status':'passed_with_limitations','audited_case_ids':['a','b']},['a','b'],rows))
        audit['skipped_uncertain_case_ids']=['a'];self.assertFalse(audit_covers_first_batch(audit,['a','b'],rows))

    def test_read_only_health_has_bounded_backoff_and_stops_on_auth_error(self):
        pause=Mock()
        with patch('vnlegal.api_health.list_remote_models',side_effect=[RemoteModelError('HTTP_503'),{'models':['fixture'],'model_count':1}]) as catalog:
            report=health_check({},'fixture',sleep=pause);self.assertTrue(report['ok']);self.assertEqual(catalog.call_count,2);pause.assert_called_once_with(1)
        with patch('vnlegal.api_health.list_remote_models',side_effect=RemoteModelError('HTTP_403')) as catalog:
            self.assertFalse(health_check({},'fixture',sleep=pause)['ok']);self.assertEqual(catalog.call_count,1)

    def test_actual_client_failure_retains_cause_and_does_not_retry_post(self):
        client=OpenAICompatibleJsonModel('fixture',allow_paid_api=True,max_calls=5,connection_family='ipv4')
        with patch.dict('os.environ',{'XAI247_BASE_URL':'https://fixture.example/v1','XAI247_API_KEY':'fixture-secret'}),patch('vnlegal.agents.remote_model.build_opener') as factory:
            factory.return_value.open.side_effect=URLError(socket.gaierror(-2,'fixture-secret'))
            with self.assertRaises(RemoteModelError):client.generate_json('role',{})
            with self.assertRaises(RemoteModelError):client.generate_json('role',{})
            self.assertEqual(factory.return_value.open.call_count,1)
            self.assertEqual(client.last_failure['category'],'dns_error')
            self.assertNotIn('fixture-secret',json.dumps(client.last_failure))

    def test_request_id_and_retry_after_are_bounded_and_key_free(self):
        self.assertEqual(response_headers({'x-request-id':'req-123','retry-after':'60'}),{'x-request-id':'req-123','retry_after_seconds':60})
        self.assertEqual(response_headers({'x-request-id':'fixture-secret'},'fixture-secret'),{})


if __name__=='__main__':unittest.main()
