"""Twenty bounded sequential requests; persist raw responses before parsing."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel, configured_credentials, RemoteModelError
from vnlegal.context_experiment import validate_extraction
from vnlegal.datasets import inside, sha256
from vnlegal.format_experiment import material, parse, recover_fence
from vnlegal.token_budget import TokenLedger, BudgetedModel


class RawAdapter:
    def __init__(self,client):self.client=client
    def __getattr__(self,name):return getattr(self.client,name)
    def generate_json(self,role,payload):
        return {'raw_content':self.client.generate_raw(role,payload['content'],payload['output_format'])}


def dump(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--run',action='store_true')
    a=p.parse_args();workspace=a.workspace.resolve()
    if not a.run:
        print('Plan only: 5 fixed cases x 2 input x 2 output = 20 POST maximum.');return
    output=workspace/'data/runs/format-comparison-v001'
    output.mkdir(parents=True,exist_ok=False) # No automatic retries/resume.
    previous=workspace/'data/runs/context-comparison-v001/selection.json'
    selection=json.loads(previous.read_text())['cases']
    if len(selection)!=5:raise ValueError('Expected five fixed cases')
    dump(output/'selection.json',{'cases':selection,'selection_sha256':sha256(previous),'benchmark':False})
    rules=(ROOT/'prompts/features-context-ab.md').read_text().replace(
        'Chỉ trả JSON theo output_schema, không thêm verified/gold/split.',
        'Theo output_contract và output_format được cấp, không thêm verified/gold/split.')
    control=workspace/'data/runs/kb-autonomous-v001'
    ledger=TokenLedger(control/'token-ledger.sqlite3')
    configs=[('json','json'),('text','json'),('text','text'),('json','text')]
    report={'status':'prepared','rows':[],'max_post_requests':20,'post_attempts':0,
            'model':'gpt-6.1-sol','budget_before':ledger.status(),
            'started_at':datetime.now(timezone.utc).isoformat(),'benchmark':False,
            'protocol':'same five cases, rotated configuration order, no critic or retries'}
    def save():
        report['budget_after']=ledger.status()
        dump(output/'summary.json',report)
    save();started=time.monotonic()
    try:
        with configured_credentials(workspace,{},'Others/config/xai247.credentials.local.json'):
            report['status']='running'
            for i,case in enumerate(selection):
                source_path=inside(workspace,case['source']['uri'])
                if sha256(source_path)!=case['source']['sha256']:raise ValueError('Changed source')
                source=source_path.read_text();bundle=case['bundle'];cid=case['case_id']
                for inf,outf in configs[i%4:]+configs[:i%4]:
                    name=inf+'-to-'+outf
                    folder=output/cid.replace(':','-')/name;folder.mkdir(parents=True)
                    prompt=material(cid,bundle['segments'],rules,inf,outf)
                    (folder/'input.txt').write_text(prompt)
                    row={'case_id':cid,'configuration':name,'input_format':inf,'output_format':outf,
                         'input_bytes':len(prompt.encode()),'status':'requesting'}
                    report['rows'].append(row)
                    client=OpenAICompatibleJsonModel('gpt-6.1-sol',allow_paid_api=True,
                        max_calls=1,max_output_tokens=4096,max_input_bytes=64000,
                        timeout=180,warn_on_output_cap=True)
                    report['post_attempts']+=1;save();t=time.monotonic()
                    try:
                        response=BudgetedModel(RawAdapter(client),ledger,control/'responses').generate_json(
                            'format_compare_v001',{'content':prompt,'output_format':outf})
                        raw=response['raw_content'];(folder/'raw.response.txt').write_text(raw)
                    except Exception as exc:
                        if isinstance(client.last_response_content,str):
                            (folder/'raw.response.txt').write_text(client.last_response_content)
                        if client.last_http_error:dump(folder/'http-error.json',client.last_http_error)
                        row['status']='service_or_accounting_error'
                        row['error_type']=type(exc).__name__
                        if isinstance(exc,RemoteModelError):row['error_reason']=str(exc)
                        raise
                    finally:
                        row['seconds']=round(time.monotonic()-t,3)
                        row['usage']=client.usage;row['provider_metadata']=client.response_metadata
                        dump(folder/'metadata.json',row);save()
                    row['raw_parse_pass']=False
                    try:
                        if client.response_metadata[-1]['finish_reason']!='stop':raise ValueError('Incomplete response')
                        value=parse(raw,outf);row['raw_parse_pass']=True
                    except Exception as exc:
                        row.update(status='parse_error',error_type=type(exc).__name__)
                        recovered,method=recover_fence(raw)
                        if recovered is not None:
                            try:
                                value=parse(recovered,outf)
                                row['recovery']=method
                                (folder/'derived.unfenced.txt').write_text(recovered)
                            except Exception:value=None
                        else:value=None
                    if value is not None:
                        dump(folder/'parsed.response.json',value)
                        try:
                            qc=validate_extraction(value,bundle,source,cid)
                            row['status']='technical_pass' if row['raw_parse_pass'] else 'pass_after_unfencing'
                            row['counts']={k:qc[k] for k in ('actor_count','event_count','feature_count','exact_normalized_duplicate_features')}
                        except Exception as exc:
                            qc={'status':'failed_validation','error_type':type(exc).__name__}
                            if type(exc) is ValueError:qc['reason']=str(exc)
                            row['status']='validation_error'
                        dump(folder/'qc.json',qc)
                    dump(folder/'metadata.json',row);save()
                    print(json.dumps({k:row.get(k) for k in ('case_id','configuration','status','seconds','usage')},ensure_ascii=False),flush=True)
            report['status']='completed_needs_assistant_source_audit'
    except Exception as exc:
        report['status']='stopped';report['error_type']=type(exc).__name__
        # Known application exceptions are already redacted; avoid arbitrary tracebacks.
    finally:
        report['seconds']=round(time.monotonic()-started,3)
        report['finished_at']=datetime.now(timezone.utc).isoformat()
        failures=[r for r in report['rows'] if r['status']!='technical_pass']
        dump(output/'final-error-batch.json',{'rows':failures,'automatic_retry':False})
        totals=defaultdict(lambda:{'requests':0,'technical_pass':0,'parse_pass':0,'prompt_tokens':0,'completion_tokens':0,'total_tokens':0,'seconds':0})
        for row in report['rows']:
            t=totals[row['configuration']];t['requests']+=1
            t['technical_pass']+=row['status']=='technical_pass';t['parse_pass']+=row.get('raw_parse_pass',False)
            t['seconds']+=row.get('seconds',0)
            for usage in row.get('usage',[]):
                for k in ('prompt_tokens','completion_tokens','total_tokens'):t[k]+=usage[k]
        report['totals']=dict(totals);save()
    print(json.dumps({'status':report['status'],'post_attempts':report['post_attempts'],'totals':report['totals']},ensure_ascii=False))
    return 0 if report['status']=='completed_needs_assistant_source_audit' else 2


if __name__=='__main__':raise SystemExit(main())
