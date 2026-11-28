"""Paired A+B versus A+B+critic experiment on five fixed cases; no benchmark."""
from collections import defaultdict
from datetime import datetime,timezone
import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import sys
import time
from jsonschema import Draft202012Validator

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.context_experiment import context_bundle,extraction_schema,critique_schema,validate_extraction,change_metrics
from vnlegal.datasets import inside,sha256
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel,configured_credentials,strict_json,RemoteModelError
from vnlegal.token_budget import TokenLedger,BudgetedModel


def dump(path,value):
    with path.open('x') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',type=Path,required=True);p.add_argument('--output',required=True)
    p.add_argument('--run',action='store_true');a=p.parse_args();workspace=a.workspace.resolve()
    if not a.run:
        print(json.dumps({'plan':'five paired cases, ten POST maximum','generation_called':False}));return
    output=inside(workspace,a.output)
    resume=output.exists()
    if resume:
        previous=strict_json((output/'summary.json').read_bytes())
        if previous.get('reason')!='Remote generation rejected: JSONDecodeError':
            raise ValueError('Existing experiment requires explicit state reconciliation')
        selection=strict_json((output/'selection.json').read_bytes())['cases']
        authorization=strict_json((output/'experiment-authorization.json').read_bytes())
    else:output.mkdir(parents=True,exist_ok=False)
    control=workspace/'data/runs/kb-autonomous-v001'
    cohort=control/'construction-cohort-v002/cohort.json'
    statistics=strict_json((cohort.parent/'statistics.json').read_bytes())
    if sha256(cohort)!=statistics['cohort_sha256']:raise ValueError('Cohort changed')
    used={'cbba:59552'}
    for directory in control.glob('construction-batch-*/cbba-*'):
        used.add(directory.name.replace('cbba-','cbba:',1))
    bands=defaultdict(list);eligible=[];selection_exclusions=[]
    for case in strict_json(cohort.read_bytes()):
        if case['case_id'] in used:continue
        source=inside(workspace,case['source']['uri'])
        if sha256(source)!=case['source']['sha256']:raise ValueError('Source changed')
        text=source.read_bytes().decode('utf-8');bundle=context_bundle(case['passages']['features'],text)
        total=sum(len(s['text']) for s in bundle['segments']+bundle['excluded'])
        removed=sum(len(s['text']) for s in bundle['excluded'])
        if len(bundle['segments'])<4 or not total or removed/total>0.45:
            selection_exclusions.append({'case_id':case['case_id'],'reason':'too_little_safe_context_after_candidate_filter'});continue
        rank=hashlib.sha256(('ab-c-v001:'+case['case_id']).encode()).hexdigest()
        bands[case['stratum'].rsplit(':',1)[-1]].append((rank,case,bundle))
    for entries in bands.values():entries.sort(key=lambda x:x[0])
    while len(eligible)<5:
        progressed=False
        for band in ['short','medium','long']:
            if bands[band] and len(eligible)<5:
                eligible.append(bands[band].pop(0));progressed=True
        if not progressed:raise ValueError('Not enough eligible cases')
    selection=[{'case_id':c['case_id'],'stratum':c['stratum'],'source':c['source'],
                'passage':c['passages']['features'],'bundle':b} for _,c,b in eligible]
    if resume:
        selection=strict_json((output/'selection.json').read_bytes())['cases']
    else:dump(output/'selection.json',{'cases':selection,'exclusions':selection_exclusions,
        'method':'fixed hash within prior construction-cohort length bands, round-robin short/medium/long',
        'representative_sample':False,'benchmark':False})
    authorization={'scope':'user requested A+B versus C on five cases after design discussion',
        'case_ids':[c['case_id'] for c in selection],'max_post_requests':10,
        'model_id':'gpt-6.1-sol','warn_on_output_cap':True,'ledger':str((control/'token-ledger.sqlite3').relative_to(workspace)),
        'autonomous_scheduler_allowed':False,'created_at':datetime.now(timezone.utc).isoformat()}
    if not resume:dump(output/'experiment-authorization.json',authorization)
    ledger=TokenLedger(control/'token-ledger.sqlite3')
    report={'status':'running','cases':[],'usage':[],'verified':False,'benchmark':False,
            'post_attempts':0,'protocol':'paired AB versus AB plus same-model critic C'}
    if resume:
        report=previous
        last=report['last_request']
        if not last.get('provider_metadata'):raise ValueError('Cannot classify unknown transport outcome')
        for row in report['cases']:
            if last['role']=='context_compare_v001_C_'+row['case_id']:
                row['variants']['C']={'status':'failed_model_json','request':last,
                    'note':'Original request is preserved and not repeated; raw invalid content was not retained by old client.'}
        report['status']='running'
        report['previous_stop']={'reason':report.pop('reason',None),'error_type':report.pop('error_type',None)}
    def save():
        report['budget']=ledger.status();report['updated_at']=datetime.now(timezone.utc).isoformat()
        temporary=output/'summary.tmp';temporary.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');temporary.replace(output/'summary.json')
    def generate(role,payload):
        if report['post_attempts']>=authorization['max_post_requests']:raise ValueError('Experiment request limit')
        report['post_attempts']+=1;save()
        client=OpenAICompatibleJsonModel('gpt-6.1-sol',allow_paid_api=True,max_calls=1,
            max_output_tokens=4096,max_input_bytes=64000,timeout=180,warn_on_output_cap=True)
        started=time.monotonic()
        try:return BudgetedModel(client,ledger,control/'responses').generate_json(role,payload)
        except RemoteModelError as exc:
            if (client.response_metadata and isinstance(client.last_response_content,str)
                    and str(exc).endswith('JSONDecodeError')):
                return {'__invalid_model_json__':True,'content':client.last_response_content}
            raise
        finally:
            report['usage'].extend(client.usage)
            report['last_request']={'role':role,'seconds':round(time.monotonic()-started,3),
                                    'usage':client.usage,'provider_metadata':client.response_metadata};save()
    def check(value,case,bundle,source):
        try:return validate_extraction(value,bundle,source,case)
        except Exception as exc:
            # Do not put source-containing schema error messages into published reports.
            result={'status':'failed_validation','error_type':type(exc).__name__,'verified':False}
            if type(exc) is ValueError:result['reason']=str(exc)
            return result
    try:
        with (output/'experiment.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with configured_credentials(workspace,{},'Others/config/xai247.credentials.local.json'):
                for entry in selection:
                    cid=entry['case_id']
                    prior=next((row for row in report['cases'] if row['case_id']==cid),None)
                    if prior and set(prior['variants'])=={'AB','C'}:continue
                    if prior:raise ValueError('Partial case requires reconciliation without repeating requests')
                    case_out=output/cid.replace(':','-');case_out.mkdir()
                    bundle=entry['bundle'];source=inside(workspace,entry['source']['uri']).read_bytes().decode('utf-8')
                    dump(case_out/'context-map.json',bundle)
                    allowed=[{k:s[k] for k in ['segment_id','text','paragraph_id','order','previous_id','next_id']} for s in bundle['segments']]
                    payload={'case_id':cid,'instructions':(ROOT/'prompts/features-context-ab.md').read_text(),
                        'segments':allowed,'output_schema':extraction_schema(cid)}
                    dump(case_out/'ab.input.json',payload)
                    row={'case_id':cid,'stratum':entry['stratum'],'allowed_segments':len(allowed),
                         'excluded_segments':len(bundle['excluded']),'variants':{}}
                    report['cases'].append(row);save()
                    baseline=generate('context_compare_v001_AB_'+cid,payload)
                    dump(case_out/'ab.response.json',baseline)
                    qc={'status':'failed_model_json'} if baseline.get('__invalid_model_json__') else check(baseline,cid,bundle,source)
                    row['variants']['AB']={**qc,'request':report['last_request']}
                    save()
                    critic_payload={'case_id':cid,'instructions':(ROOT/'prompts/features-context-critic-c.md').read_text(),
                        'extraction_rules':payload['instructions'],'segments':allowed,'candidate':baseline,
                        'output_schema':critique_schema(cid)}
                    dump(case_out/'c.input.json',critic_payload)
                    critique=generate('context_compare_v001_C_'+cid,critic_payload)
                    dump(case_out/'c.response.json',critique)
                    try:
                        Draft202012Validator(critique_schema(cid)).validate(critique)
                        qc=check(critique['revision'],cid,bundle,source)
                        allowed_ids={s['segment_id'] for s in bundle['segments']}
                        if any(not set(change['evidence_ids'])<=allowed_ids for change in critique['changes']):
                            raise ValueError('Critique change cites unknown/excluded segment')
                        qc['changes_reported']=len(critique['changes'])
                        qc['actual_feature_changes']=change_metrics(baseline,critique['revision']) if 'features' in baseline else {'baseline_json_invalid':True}
                    except Exception as exc:qc={'status':'failed_validation','error_type':type(exc).__name__,'verified':False}
                    row['variants']['C']={**qc,'request':report['last_request']};save()
            report['status']='completed_paired_outputs_needs_semantic_review'
    except Exception as exc:
        report.update(status='blocked_service' if isinstance(exc,RemoteModelError) else 'blocked_technical',error_type=type(exc).__name__)
        if isinstance(exc,RemoteModelError):report['reason']=str(exc)
    finally:
        report['reported_total_tokens']=sum(u['total_tokens'] for u in report['usage']);save()
    print(json.dumps({'status':report['status'],'cases':len(report['cases']),
        'post_attempts':report['post_attempts'],'reported_total_tokens':report['reported_total_tokens']},ensure_ascii=False))
    return 0 if report['status']=='completed_paired_outputs_needs_semantic_review' else 2


if __name__=='__main__':raise SystemExit(main())
