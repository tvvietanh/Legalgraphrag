"""Run exactly two authorized pilot extractions under a persistent token ledger."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel, configured_credentials, strict_json
from vnlegal.pilot_inputs import audit_inputs
from vnlegal.enrichment_validation import validate_enrichment
from vnlegal.datasets import inside, sha256
from vnlegal.token_budget import TokenLedger, BudgetedModel


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--output',required=True)
    p.add_argument('--allow-paid-api',action='store_true')
    a=p.parse_args()
    workspace=a.workspace.resolve()
    folder=workspace/'data/review/task-09-01-fact-input-v001'
    control=workspace/'data/runs/kb-autonomous-v001'
    approval=strict_json((control/'authorization.json').read_bytes())
    if not a.allow_paid_api or approval.get('paid_api_token_limit')!=10_000_000:
        raise ValueError('Explicit authorized 10M-token run required')
    pin=approval['pilot_manifest_sha256']
    audit=audit_inputs(workspace,str(folder.relative_to(workspace)),pin)
    output=inside(workspace,a.output)
    output.mkdir(parents=True,exist_ok=False)
    ledger=TokenLedger(control/'token-ledger.sqlite3')
    client=OpenAICompatibleJsonModel('gpt-6.1-sol',allow_paid_api=True,max_calls=2,
        max_output_tokens=2048,max_input_bytes=16000,timeout=120)
    model=BudgetedModel(client,ledger,control/'responses')
    source=(folder/'case-source.txt').read_bytes().decode('utf-8')
    result={'status':'running','case_id':audit['case_id'],'kinds':{},'verified':False}
    # Credential contents are read only for the approved API task, never printed/copied.
    try:
        with configured_credentials(workspace,{},'Others/config/xai247.credentials.local.json'):
            for kind in ('features','decision'):
                passage=strict_json((folder/(kind+'.input.json')).read_bytes())
                schema=strict_json((folder/(kind+'.output.schema.json')).read_bytes())
                payload={'instructions':(folder/('prompt-'+kind+'.md')).read_text(),
                         'input':passage,'output_schema':schema}
                value=model.generate_json('extract_'+kind,payload)
                with (output/(kind+'.response.json')).open('x') as stream:
                    json.dump(value,stream,ensure_ascii=False,indent=2)
                try:
                    checks=validate_enrichment(value,kind,schema,passage,source)
                    status='technical_checks_passed_needs_review'
                except Exception as exc:
                    checks={'error_type':type(exc).__name__,'verified':False}
                    status='needs_correction'
                result['kinds'][kind]={'status':status,'checks':checks,
                    'review_id':'fact-pilot-'+kind+'-001',
                    'source_lines_hint':'See pinned input audit and original TXT',
                    'response_sha256':sha256(output/(kind+'.response.json'))}
        result['status']='candidate_outputs_recorded'
    except Exception as exc:
        result.update(status='blocked',error_type=type(exc).__name__)
    finally:
        result['budget']=ledger.status()
        result['usage']=client.usage
        with (output/'validation.json').open('x') as stream:
            json.dump(result,stream,ensure_ascii=False,indent=2)
    print(json.dumps({'status':result['status'],'kinds':{k:v['status'] for k,v in result['kinds'].items()},
                      'budget':result['budget']},ensure_ascii=False))
    return 0 if result['status']=='candidate_outputs_recorded' else 2


if __name__=='__main__':raise SystemExit(main())
