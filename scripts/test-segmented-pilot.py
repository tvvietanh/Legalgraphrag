"""Explicit segmented-ID pilot, preserving wire and canonical outputs separately."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel,configured_credentials,strict_json,RemoteModelError
from vnlegal.token_budget import BudgetedModel,TokenLedger
from vnlegal.datasets import inside
from vnlegal.pilot_inputs import audit_inputs
from vnlegal.segmented_evidence import segment_passage,wire_schema,materialize


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',type=Path,required=True);p.add_argument('--output',required=True)
    p.add_argument('--limit-parameter',choices=['max_completion_tokens','max_tokens'],required=True)
    p.add_argument('--kinds',nargs='+',choices=['features','decision'],default=['features','decision'])
    p.add_argument('--batch-id',default='v001')
    p.add_argument('--allow-paid-api',action='store_true');a=p.parse_args()
    if not a.allow_paid_api:
        print(json.dumps({'plan':'segmented pilot, cap4096 per kind','kinds':a.kinds,'generation_called':False}));return
    workspace=a.workspace.resolve();output=inside(workspace,a.output);output.mkdir(parents=True,exist_ok=False)
    control=workspace/'data/runs/kb-autonomous-v001'
    approval=strict_json((control/'authorization.json').read_bytes())
    folder=workspace/'data/review/task-09-01-fact-input-v001'
    audit_inputs(workspace,str(folder.relative_to(workspace)),approval['pilot_manifest_sha256'])
    source=(folder/'case-source.txt').read_bytes().decode('utf-8')
    ledger=TokenLedger(control/'token-ledger.sqlite3');report={'status':'running','kinds':{},'usage':[],'verified':False}
    def dump(name,value):
        with (output/name).open('x') as f:json.dump(value,f,ensure_ascii=False,indent=2)
    try:
        with configured_credentials(workspace,{},'Others/config/xai247.credentials.local.json'):
            for kind in a.kinds:
                passage=strict_json((folder/(kind+'.input.json')).read_bytes())
                schema=strict_json((folder/(kind+'.output.schema.json')).read_bytes())
                bundle=segment_passage(passage,source);dump(kind+'.segments.json',bundle)
                payload={'case_id':passage['case_id'],
                    'instructions':(ROOT/'prompts'/('extract-segmented-'+kind+'.md')).read_text(),
                    'segments':[{k:row[k] for k in ('segment_id','text')} for row in bundle['segments']],
                    'output_schema':wire_schema(schema)}
                client=OpenAICompatibleJsonModel('gpt-6.1-sol',allow_paid_api=True,max_calls=1,
                    max_output_tokens=4096,max_input_bytes=20000,timeout=180,output_limit_parameter=a.limit_parameter)
                model=BudgetedModel(client,ledger,control/'responses')
                try:
                    value=model.generate_json('segmented_pilot_'+a.batch_id+'_'+kind,payload)
                    dump(kind+'.wire.json',value)
                    try:
                        canonical,checks=materialize(value,kind,schema,passage,source,bundle)
                        dump(kind+'.response.json',canonical)
                        spans={(e['start'],e['end']) for e in canonical['evidence']}
                        row={'status':'technical_checks_passed','checks':checks,'segments':len(bundle['segments']),
                            'distinct_evidence_spans':len(spans),
                            'whole_input_spans':sum((e['start'],e['end'])==(passage['source_start'],passage['source_end'])
                                                   for e in canonical['evidence']),
                            'max_span_characters':max((b-a for a,b in spans),default=0)}
                    except Exception as exc:row={'status':'needs_correction','error_type':type(exc).__name__}
                    report['kinds'][kind]=row
                except RemoteModelError as exc:
                    report['kinds'][kind]={'status':'failed_provider','reason':str(exc)}
                    break
                finally:report['usage'].extend(client.usage)
            report['status']='passed_candidate' if len(report['kinds'])==len(a.kinds) and all(
                row['status']=='technical_checks_passed' for row in report['kinds'].values()) else 'needs_review'
    except Exception as exc:report.update(status='blocked',error_type=type(exc).__name__)
    finally:
        report['budget']=ledger.status()
        report['reported_total_tokens']=sum(row['total_tokens'] for row in report['usage'])
        dump('summary.json',report)
    print(json.dumps(report,ensure_ascii=False))
    return 0 if report['status']=='passed_candidate' else 2


if __name__=='__main__':raise SystemExit(main())
