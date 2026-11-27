"""Explicit bounded API checks; leave autonomous scheduling stopped."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from vnlegal.agents.remote_model import (OpenAICompatibleJsonModel,RemoteModelError,
    configured_credentials,list_remote_models,strict_json)
from vnlegal.datasets import inside
from vnlegal.enrichment_validation import validate_enrichment
from vnlegal.pilot_inputs import audit_inputs
from vnlegal.token_budget import BudgetedModel,TokenLedger


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--allow-paid-api',action='store_true')
    args=parser.parse_args()
    if not args.allow_paid_api:
        print(json.dumps({'status':'plan_only','max_post_requests':3,'max_total_output_tokens':4224,
            'generation_called':False}));return 0
    workspace=args.workspace.resolve();output=inside(workspace,args.output)
    output.mkdir(parents=True,exist_ok=False)
    control=workspace/'data/runs/kb-autonomous-v001'
    approval=strict_json((control/'authorization.json').read_bytes())
    folder=workspace/'data/review/task-09-01-fact-input-v001'
    audit_inputs(workspace,str(folder.relative_to(workspace)),approval['pilot_manifest_sha256'])
    source=(folder/'case-source.txt').read_bytes().decode('utf-8')
    ledger=TokenLedger(control/'token-ledger.sqlite3')
    result={'status':'running','tests':{},'usage':[],'verified':False,
            'autonomous_run_authorized_by_this_test':False,'max_post_requests':3}
    try:
        with configured_credentials(workspace,{},'Others/config/xai247.credentials.local.json'):
            catalog=list_remote_models({})
            available='gpt-6.1-sol' in catalog['models']
            result['tests']['catalog']={'status':'passed' if available else 'failed',
                'models':catalog['model_count'],'requested_model_available':available}
            if not available:raise ValueError('Requested model absent from catalog')
            for kind,cap in [('smoke',128),('features',2048),('decision',2048)]:
                client=OpenAICompatibleJsonModel('gpt-6.1-sol',allow_paid_api=True,max_calls=1,
                    max_output_tokens=cap,max_input_bytes=16000,timeout=120)
                model=BudgetedModel(client,ledger,control/'responses')
                if kind=='smoke':
                    payload={'instruction':'Return exactly {"ok":true,"language":"vi"}. Synthetic connectivity test; no legal case.'}
                else:
                    passage=strict_json((folder/(kind+'.input.json')).read_bytes())
                    schema=strict_json((folder/(kind+'.output.schema.json')).read_bytes())
                    payload={'instructions':(folder/('prompt-'+kind+'.md')).read_text(),
                        'input':passage,'output_schema':schema}
                try:
                    # Explicit new user-approved test batch after the client fix.
                    # Old uncertain extract_features request/hold remains untouched.
                    value=model.generate_json('xai247_live_v001_'+kind,payload)
                    with (output/(kind+'.response.json')).open('x') as stream:
                        json.dump(value,stream,ensure_ascii=False,indent=2)
                    try:
                        if kind=='smoke':
                            if value!={'ok':True,'language':'vi'}:raise ValueError('Unexpected smoke JSON')
                            checks={'json_contract_passed':True}
                        else:checks=validate_enrichment(value,kind,schema,passage,source)
                        row={'status':'passed','checks':checks}
                    except Exception as exc:
                        row={'status':'failed_validation','error_type':type(exc).__name__}
                    row['review_id']='live-test-v001-'+kind
                    result['tests'][kind]=row
                except RemoteModelError as exc:
                    result['tests'][kind]={'status':'failed_transport_or_provider',
                        'reason':str(exc),'review_id':'live-test-v001-'+kind}
                    # Do not send more paid requests after a failed service/identity check.
                    break
                finally:
                    result['usage'].extend(client.usage)
            result['status']='passed' if len(result['tests'])==4 and all(
                row['status']=='passed' for row in result['tests'].values()) else 'needs_review'
    except Exception as exc:
        result.update(status='blocked',error_type=type(exc).__name__)
        if isinstance(exc,RemoteModelError):result['reason']=str(exc)
    finally:
        result['budget']=ledger.status()
        result['reported_total_tokens']=sum(row['total_tokens'] for row in result['usage'])
        with (output/'summary.json').open('x') as stream:
            json.dump(result,stream,ensure_ascii=False,indent=2)
    print(json.dumps({'status':result['status'],'tests':{k:v['status'] for k,v in result['tests'].items()},
        'reported_total_tokens':result['reported_total_tokens'],'budget':result['budget']},ensure_ascii=False))
    return 0 if result['status']=='passed' else 2


if __name__=='__main__':raise SystemExit(main())
