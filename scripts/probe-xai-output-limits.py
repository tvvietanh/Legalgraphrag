"""Two short, explicitly approved cap probes; never accept over-cap output."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel,configured_credentials,RemoteModelError
from vnlegal.token_budget import TokenLedger,BudgetedModel
from vnlegal.datasets import inside


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',type=Path,required=True);p.add_argument('--output',required=True)
    p.add_argument('--allow-paid-api',action='store_true');a=p.parse_args()
    if not a.allow_paid_api:
        print(json.dumps({'plan':'2 synthetic POST probes, cap32 each','generation_called':False}));return
    workspace=a.workspace.resolve();output=inside(workspace,a.output);output.mkdir(parents=True,exist_ok=False)
    control=workspace/'data/runs/kb-autonomous-v001';ledger=TokenLedger(control/'token-ledger.sqlite3')
    report={'scope':'provider_cap_behavior_not_legal_extraction','probes':[],
            'automatic_parameter_switch':False,'all_outputs_unverified':True}
    try:
        with configured_credentials(workspace,{},'Others/config/xai247.credentials.local.json'):
            for parameter in ('max_completion_tokens','max_tokens'):
                client=OpenAICompatibleJsonModel('gpt-6.1-sol',allow_paid_api=True,
                    max_calls=1,max_output_tokens=32,max_input_bytes=16000,timeout=120,
                    output_limit_parameter=parameter)
                model=BudgetedModel(client,ledger,control/'responses')
                row={'parameter':parameter,'cap':32}
                try:
                    model.generate_json('cap_probe_v001_'+parameter,{'instruction':
                        'Synthetic API cap test. Return one JSON object with key numbers and '
                        'an array of all integers from 0 to 199. Do not shorten the array.'})
                    row['client_result']='completed'
                except RemoteModelError as exc:row.update(client_result='rejected',reason=str(exc))
                row.update(usage=client.usage,metadata=client.response_metadata)
                report['probes'].append(row)
                if not client.response_metadata:
                    # Auth/network failure is not a reason to try other paid probes.
                    break
    finally:
        report['budget']=ledger.status()
        report['reported_total_tokens']=sum(u['total_tokens'] for row in report['probes'] for u in row['usage'])
        with (output/'summary.json').open('x') as stream:json.dump(report,stream,ensure_ascii=False,indent=2)
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
