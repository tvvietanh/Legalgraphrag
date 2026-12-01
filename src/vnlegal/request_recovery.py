"""Offline recovery of complete cache/JSON/SSE responses. No network access."""
import hashlib
from io import BytesIO
from .agents.remote_model import strict_json
from .sse_response import assemble_sse


def valid_usage(usage):
    return (isinstance(usage,dict) and all(type(usage.get(k)) is int and usage[k]>=0
        for k in ('prompt_tokens','completion_tokens','total_tokens'))
        and usage['total_tokens']==usage['prompt_tokens']+usage['completion_tokens'])


def completed_response(folder,cache,model,identifier):
    candidates=[('cache',cache),('json',folder/'raw-response.json'),('sse',folder/'raw-response.sse')]
    for kind,path in candidates:
        if not path.exists():continue
        data=path.read_bytes()
        try:
            if kind=='cache':
                value=strict_json(data)
                if value.get('request_id')!=identifier or value.get('model_id')!=model or value.get('revision') is not None:
                    continue
                content=value['response']['raw_content'];usage=value['usage']
                metadata=value['response_metadata'];finish=metadata[-1]['finish_reason']
                transport=value.get('transport',{})
            else:
                envelope=(assemble_sse(BytesIO(data),strict_json,lambda *args:None) if kind=='sse' else strict_json(data))
                if envelope.get('model')!=model or len(envelope['choices'])!=1:continue
                choice=envelope['choices'][0];finish=choice['finish_reason']
                content=choice['message']['content'];usage=envelope['usage']
                metadata=[{'finish_reason':finish,'reported_completion_tokens':usage.get('completion_tokens'),
                    'requested_output_cap':4096,'cap_respected':usage.get('completion_tokens',0)<=4096}]
                transport={'wire_format':kind,'recovered_offline':True}
            if not isinstance(content,str) or not valid_usage(usage) or not isinstance(finish,str) or not finish:
                continue
            return {'raw_content':content,'usage':usage,'provider_metadata':metadata,'transport':transport,
                'source':str(path),'sha256':hashlib.sha256(data).hexdigest(),'kind':kind}
        except (ValueError,KeyError,TypeError,IndexError,AttributeError):
            continue
    return None


def provider_stop_reason(error):
    """Distinguish explicit provider quota/auth errors from transient throttling."""
    if not error:return None
    status=error.get('status')
    if status==401:return 'provider_authentication_required'
    if status==403:return 'provider_access_denied'
    if status==402:return 'provider_payment_required'
    try:
        body=strict_json(error.get('body_redacted',''))
        value=body.get('error',body)
        codes={c.lower() for c in (value.get('code'),value.get('type')) if isinstance(c,str)} if isinstance(value,dict) else set()
        if codes & {'insufficient_quota','insufficient_balance','quota_exhausted','credits_exhausted',
                'token_balance_exhausted','insufficient_funds','not_enough_tokens','balance_insufficient',
                'pack_exhausted'}:
            return 'provider_budget_exhausted'
    except (ValueError,TypeError,AttributeError):pass
    return None
