"""Offline session gates; transport failures remain fail-closed in the runner."""


def request_reservation(role, payload, output_cap):
    import json
    content=json.dumps(payload,ensure_ascii=False,sort_keys=True,allow_nan=False)
    return len(content.encode())+len(role.encode())+4096+output_cap


def quality_gate(rows, window=5):
    received=[r for r in rows if r['status'] in ('technical_pass','validation_failed','parse_failed')][-window:]
    failed=sum(r['status']!='technical_pass' for r in received)
    return {'blocked':len(received)==window and failed/len(received)>=0.5,
            'sample_size':len(received),'failed':failed,'window':window,'failure_ratio_limit':0.5}


class SessionLimit:
    def __init__(self, max_requests=5, max_reserved_tokens=100000):
        if max_requests<1 or max_reserved_tokens<1:raise ValueError('Positive session limits required')
        self.max_requests=max_requests;self.max_reserved_tokens=max_reserved_tokens
        self.requests=0;self.reserved_tokens=0

    def stop_reason(self, reservation):
        if self.requests>=self.max_requests:return 'session_request_limit'
        if self.reserved_tokens+reservation>self.max_reserved_tokens:return 'session_token_reservation_limit'
        return None

    def record(self, reservation):
        reason=self.stop_reason(reservation)
        if reason:raise ValueError(reason)
        self.requests+=1;self.reserved_tokens+=reservation
