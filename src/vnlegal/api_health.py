"""Bounded read-only health checks; never retries a model POST."""
import time
from .agents.remote_model import list_remote_models,RemoteModelError


def health_check(profile,model_id,*,attempts=3,sleep=time.sleep):
    if type(attempts) is not int or not 1<=attempts<=3:raise ValueError('Health attempts must be 1..3')
    rows=[]
    for i in range(attempts):
        started=time.monotonic()
        try:
            catalog=list_remote_models(profile)
            row={'ok':model_id in catalog['models'],'model_present':model_id in catalog['models'],
                 'model_count':catalog['model_count']}
        except RemoteModelError as exc:
            # The transport has already removed raw URLs, keys and chained messages.
            row={'ok':False,'reason':str(exc)}
        row['seconds']=round(time.monotonic()-started,3);rows.append(row)
        if row['ok']:break
        reason=row.get('reason','')
        if any(code in reason for code in ('HTTP_401','HTTP_403','HTTP_429')) or row.get('model_present') is False:break
        if i+1<attempts:sleep(2**i)
    return {'ok':rows[-1]['ok'],'checks':rows,'generation_called':False,
            'generation_readiness_proven':False}
