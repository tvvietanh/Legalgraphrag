"""Credential-free transport diagnostics; no automatic billable retries."""
import socket
import ssl
from urllib.error import HTTPError,URLError


def response_headers(headers,secret=''):
    result={}
    if not hasattr(headers,'get'):return result
    for name in ('x-request-id','request-id','cf-ray'):
        value=headers.get(name)
        if (isinstance(value,str) and 0<len(value)<=160
                and all(c.isascii() and (c.isalnum() or c in '._:-') for c in value)
                and not (secret and secret in value) and not value.startswith(('sk-','hf_'))):
            result[name]=value
    retry=headers.get('retry-after')
    if isinstance(retry,str) and retry.isascii() and retry.isdigit() and len(retry)<=5:
        result['retry_after_seconds']=min(int(retry),3600)
    return result


def failure_details(exc,phase):
    cause=exc.reason if isinstance(exc,URLError) and not isinstance(exc,HTTPError) else exc
    status=exc.code if isinstance(exc,HTTPError) and type(exc.code) is int else None
    if status is not None:
        category=('http_auth' if status==401 else 'http_forbidden' if status==403 else
                  'http_rate_limit' if status==429 else 'http_service' if 500<=status<=599 else 'http_error')
    elif isinstance(cause,socket.gaierror):category='dns_error'
    elif isinstance(cause,ssl.SSLCertVerificationError):category='tls_certificate_error'
    elif isinstance(cause,ssl.SSLError):category='tls_error'
    elif isinstance(cause,(TimeoutError,socket.timeout)):category='timeout'
    elif isinstance(cause,ConnectionResetError):category='connection_reset'
    elif isinstance(cause,ConnectionRefusedError):category='connection_refused'
    elif isinstance(cause,OSError) or isinstance(exc,URLError):category='transport_error'
    else:category='response_validation' if phase in ('decode','validate_usage','validate_model','parse_output','reading_stream') else 'client_error'
    result={'category':category,'phase':phase,'exception_type':type(exc).__name__,
            'cause_type':type(cause).__name__,'http_status':status,
            'request_outcome':'unknown','automatic_post_retry':False}
    for name in ('errno','verify_code'):
        value=getattr(cause,name,None)
        if type(value) is int:result[name]=value
    return result
