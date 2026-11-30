"""Run prebuilt case prompts sequentially with raw persistence and a shared ledger."""
import argparse
from collections import Counter
from datetime import datetime,timezone
import fcntl
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel,configured_credentials,RemoteModelError,strict_json
from vnlegal.datasets import inside,sha256
from vnlegal.extraction_batch import quality
from vnlegal.token_budget import TokenLedger,BudgetedModel
from vnlegal.batch_recovery import resume_plan,audit_covers_first_batch
from vnlegal.api_health import health_check
from vnlegal.extraction_safety import SessionLimit,request_reservation,quality_gate


class HealthCheckUnavailable(RemoteModelError):pass


def dump(path,value):
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n');temporary.replace(path)


class RawAdapter:
    def __init__(self,client,folder):
        self.client,self.folder=client,folder;self.saved_wire='';self.saved_content=''
        if client.stream:client.stream_observer=self.persist_stream
    def persist_stream(self,wire,content):
        for name,value,previous in [('raw-response.sse',wire,self.saved_wire),('raw-content.txt',content,self.saved_content)]:
            if value.startswith(previous):
                with (self.folder/name).open('a') as stream:stream.write(value[len(previous):])
            else:(self.folder/name).write_text(value)
        self.saved_wire,self.saved_content=wire,content
    def __getattr__(self,name):return getattr(self.client,name)
    def generate_json(self,role,payload):
        try:
            raw=self.client.generate_raw(role,payload['content'],'json')
            return {'raw_content':raw}
        finally:
            # Save even when accounting/model identity validation fails later.
            if self.client.last_response_envelope is not None:
                filename='raw-response.sse' if self.client.transport_metadata.get('wire_format')=='sse' else 'raw-response.json'
                (self.folder/filename).write_text(self.client.last_response_envelope)
            if isinstance(self.client.last_response_content,str):
                (self.folder/'raw-content.txt').write_text(self.client.last_response_content)
            if self.client.last_http_error:dump(self.folder/'http-error.json',self.client.last_http_error)
            if self.client.last_failure:dump(self.folder/'transport-error.json',self.client.last_failure)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--status',action='store_true')
    p.add_argument('--health-check',action='store_true')
    p.add_argument('--plan-resume',action='store_true')
    p.add_argument('--resume-skip-uncertain',action='store_true')
    p.add_argument('--stream',action='store_true')
    p.add_argument('--max-new-requests',type=int,default=5,choices=range(1,501))
    p.add_argument('--max-session-tokens',type=int,default=100000)
    p.add_argument('--acknowledge-quality-review',action='store_true')
    p.add_argument('--run',action='store_true');p.add_argument('--through',type=int,default=5,choices=range(5,501,5))
    a=p.parse_args();workspace=a.workspace.resolve();out=workspace/'data/runs/kb-extraction-500-v001'
    session=SessionLimit(a.max_new_requests,a.max_session_tokens)
    manifest=strict_json((out/'manifest.json').read_bytes())
    if sha256(out/'selection.jsonl')!=manifest['selection_sha256']:raise ValueError('Changed selection')
    selection=[strict_json(line) for line in (out/'selection.jsonl').read_text().splitlines()]
    if len(selection)!=500 or len({r['case_id'] for r in selection})!=500:raise ValueError('Invalid selection')
    if a.health_check:
        with configured_credentials(workspace,{},'Others/config/xai247.credentials.local.json'):
            print(json.dumps(health_check({'timeout':10,'connection_family':'ipv4'},manifest['model']),indent=2));return
    if a.plan_resume:
        summary=strict_json((out/'summary.json').read_bytes())
        saved={r['case_id'] for r in summary['rows'] if any((out/'responses'/r['case_id'].replace(':','-')/name).exists()
            for name in ('raw-response.json','raw-response.sse','raw-content.txt','output.json'))}
        print(json.dumps(resume_plan(summary,saved),ensure_ascii=False,indent=2));return
    if a.status:
        summary=strict_json((out/'summary.json').read_bytes()) if (out/'summary.json').exists() else {}
        checkpoint=strict_json((out/'checkpoint.json').read_bytes())
        active=False
        try:
            with (out/'runner.lock').open('r') as lock:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);fcntl.flock(lock,fcntl.LOCK_UN)
                except BlockingIOError:active=True
        except FileNotFoundError:pass
        print(json.dumps({'status':checkpoint['status'],'runner_active':active,'prepared':len(selection),
            'input_ready':sum(r['status']=='ready' for r in selection),
            'input_blocked':sum(r['status']=='input_blocked' for r in selection),
            'processed':len(summary.get('rows',[])),'post_attempts':checkpoint['post_attempts'],
            'counts':summary.get('counts',{}),'usage':summary.get('reported_usage',{}),
            'stop_reason':summary.get('stop_reason'),'pause_reason':summary.get('pause_reason'),
            'session_safety':summary.get('session_safety'),'quality_gate':quality_gate(summary.get('rows',[])),
            'generation_called':False},ensure_ascii=False,indent=2));return
    if not a.run:
        print(json.dumps({'prepared':len(selection),'through':a.through,'api_called':False}));return
    ledger=TokenLedger(inside(workspace,manifest['ledger']))
    with (out/'runner.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        checkpoint=strict_json((out/'checkpoint.json').read_bytes())
        resumable=checkpoint['status'] in ('prepared','awaiting_source_audit','paused_at_batch_boundary','paused_service_health')
        if checkpoint['status']=='paused_quality_review':resumable=a.acknowledge_quality_review
        if not resumable and not (a.resume_skip_uncertain and checkpoint['status']=='stopped_requires_reconciliation'):
            raise ValueError('Run not resumable automatically; reconcile uncertain requests first')
        summary_path=out/'summary.json'
        summary=strict_json(summary_path.read_bytes()) if summary_path.exists() else {
            'status':'running','rows':[],'started_at':datetime.now(timezone.utc).isoformat(),
            'budget_before':ledger.status(),'model':manifest['model'],'verified':False}
        attempted={r['case_id'] for r in summary['rows']}
        if a.resume_skip_uncertain:
            saved={r['case_id'] for r in summary['rows'] if any((out/'responses'/r['case_id'].replace(':','-')/name).exists()
                for name in ('raw-response.json','raw-response.sse','raw-content.txt','output.json'))}
            decision=resume_plan(summary,saved)
            directory=out/'resume-decisions';directory.mkdir(exist_ok=True)
            stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            decision.update(previous_status=checkpoint['status'],previous_stop_reason=summary.get('stop_reason'),
                            ledger_before=ledger.status(),cli_flag='--resume-skip-uncertain')
            dump(directory/(stamp+'.json'),decision)
            for row in summary['rows']:
                if row['case_id'] in decision['skip_case_ids']:row['status']='request_uncertain';row['routing']='quarantine'
            summary.pop('stop_reason',None);summary.pop('stop_error_type',None)
        def save(status):
            checkpoint['status']=status
            checkpoint['post_attempts']=sum(r.get('post_attempted',r['status']!='input_blocked') for r in summary['rows'])
            checkpoint['completed_case_ids']=[r['case_id'] for r in summary['rows'] if r['status']!='requesting']
            summary['status']=status;summary['updated_at']=datetime.now(timezone.utc).isoformat()
            summary['session_safety']={'max_new_requests':session.max_requests,
                'max_reserved_tokens':session.max_reserved_tokens,'new_requests':session.requests,
                'reserved_tokens':session.reserved_tokens,'automatic_post_retry':False,
                'quality_review_acknowledged':a.acknowledge_quality_review}
            summary['budget_after']=ledger.status();summary['counts']=dict(Counter(r['status'] for r in summary['rows']))
            summary['reported_usage']={k:sum(u[k] for r in summary['rows'] for u in r.get('usage',[]))
                for k in ('prompt_tokens','completion_tokens','total_tokens')}
            summary['flag_counts']=dict(Counter(label for r in summary['rows'] for label in r.get('flags',[])))
            seen_ids={r['case_id'] for r in summary['rows']}
            summary.update(prepared_count=len(selection),input_ready_count=sum(r['status']=='ready' for r in selection),
                input_blocked_count=sum(r['status']=='input_blocked' for r in selection),
                remaining_not_sent=len(selection)-len(seen_ids),
                remaining_ready_not_sent=sum(r['status']=='ready' and r['case_id'] not in seen_ids for r in selection),
                first_batch_gate_passed=checkpoint['first_batch_audited'])
            dump(summary_path,summary);dump(out/'checkpoint.json',checkpoint)
            if summary['rows']:
                batch=summary['rows'][-1]['batch'];batch_rows=[r for r in summary['rows'] if r['batch']==batch]
                if len(batch_rows)==5 and all(r['status']!='requesting' for r in batch_rows):
                    dump(out/'batches'/f'batch-{batch:03d}.json',{'batch':batch,'status':'processed',
                        'case_ids':[r['case_id'] for r in batch_rows],'counts':dict(Counter(r['status'] for r in batch_rows))})
            dump(out/'error-batch.json',{'retry_authorized':False,'rows':[r for r in summary['rows']
                if r['status']!='technical_pass' or r.get('flags')],'not_sent':500-len(summary['rows'])})
        try:
            summary.pop('pause_reason',None)
            if quality_gate(summary['rows'])['blocked'] and not a.acknowledge_quality_review:
                summary['pause_reason']='recent_output_failure_ratio';save('paused_quality_review');return 2
            session_rows=[]
            with configured_credentials(workspace,{},'Others/config/xai247.credentials.local.json'):
                preflight_needed=True;new_requests=0
                for i,entry in enumerate(selection[:a.through]):
                    cid=entry['case_id']
                    if cid in attempted:continue
                    if new_requests>=a.max_new_requests:
                        summary['pause_reason']='session_request_limit';break
                    if (out/'stop-requested.json').exists():
                        save('paused_at_batch_boundary');return 0
                    if i>=5 and not checkpoint['first_batch_audited']:
                        audit=strict_json((out/'first-batch-source-audit.json').read_bytes())
                        first_ids=[r['case_id'] for r in selection[:5]]
                        if not audit_covers_first_batch(audit,first_ids,summary['rows']):
                            raise ValueError('First batch needs source audit')
                        checkpoint['first_batch_audited']=True
                    if len(summary['rows'])>=500:raise ValueError('Request scope exhausted')
                    if entry['status']=='input_blocked':
                        response_dir=out/'responses'/cid.replace(':','-');response_dir.mkdir(parents=True,exist_ok=False)
                        row={'case_id':cid,'batch':entry['batch'],'status':'input_blocked','routing':'quarantine',
                            'flags':['source_boundary_uncertain'],'reason':entry.get('block_reason'),
                            'post_attempted':False,'usage':[]}
                        summary['rows'].append(row);attempted.add(cid)
                        dump(response_dir/'validation.json',row);save('running');continue
                    request_path=inside(workspace,entry['request']);folder=request_path.parent
                    if sha256(request_path)!=entry['request_sha256'] or sha256(folder/'source-map.json')!=entry['source_map_sha256']:
                        raise ValueError('Changed input material')
                    request=strict_json(request_path.read_bytes());mapping=strict_json((folder/'source-map.json').read_bytes())
                    payload={'content':request['content'],'output_format':'json'}
                    reservation=request_reservation(request['role'],payload,4096)
                    limit_reason=session.stop_reason(reservation)
                    if limit_reason:
                        summary['pause_reason']=limit_reason;break
                    source_path=inside(workspace,entry['source']['uri'])
                    if sha256(source_path)!=entry['source']['sha256']:raise ValueError('Changed source')
                    source=source_path.read_text();response_dir=out/'responses'/cid.replace(':','-')
                    if preflight_needed or i%5==0:
                        health=health_check({'timeout':10,'connection_family':'ipv4'},manifest['model'])
                        with (out/'health-checks.jsonl').open('a') as stream:stream.write(json.dumps(health)+'\n')
                        if not health['ok']:raise HealthCheckUnavailable('Read-only batch health check failed; no new POST sent')
                        preflight_needed=False
                    response_dir.mkdir(parents=True,exist_ok=False)
                    client=OpenAICompatibleJsonModel(manifest['model'],allow_paid_api=True,max_calls=1,
                        max_input_bytes=50000,max_output_tokens=4096,timeout=300,warn_on_output_cap=True,connection_family='ipv4',stream=a.stream)
                    row={'case_id':cid,'batch':entry['batch'],'status':'requesting','flags':[],'post_attempted':True}
                    summary['rows'].append(row);save('running');t=time.monotonic()
                    new_requests+=1
                    session.record(reservation)
                    try:
                        value=BudgetedModel(RawAdapter(client,response_dir),ledger,
                            workspace/'data/runs/kb-autonomous-v001/responses').generate_json(
                                request['role'],payload)
                    except Exception as exc:
                        row.update(status='request_uncertain',routing='quarantine',error_type=type(exc).__name__)
                        if isinstance(exc,RemoteModelError):row['error_reason']=str(exc)
                        row['failure_details']=client.last_failure
                        dump(response_dir/'validation.json',{'status':'request_uncertain','routing':'quarantine',
                            'verified':False,'flags':[],'error_type':type(exc).__name__})
                        raise
                    finally:
                        row.update(seconds=round(time.monotonic()-t,3),usage=client.usage,
                                   provider_metadata=client.response_metadata,post_attempted=bool(client.calls_started))
                        row['transport']=client.transport_metadata
                        dump(response_dir/'metadata.json',row);save('running')
                    try:
                        if client.response_metadata[-1]['finish_reason']!='stop':raise ValueError('Incomplete response')
                        parsed=strict_json(value['raw_content'])
                    except (ValueError,TypeError):
                        row['status']='parse_failed';validation={'status':'parse_failed','verified':False,'flags':[]}
                    else:
                        dump(response_dir/'output.json',parsed)
                        validation=quality(parsed,mapping['bundle'],source,cid)
                        row['status']=validation['status'];row['flags']=sorted({f['label'] for f in validation['flags']})
                    row['routing']=('candidate_ready_for_trial_graph' if row['status']=='technical_pass' and not row['flags']
                        else 'candidate_requires_review' if row['status']=='technical_pass' else 'quarantine')
                    validation['routing']=row['routing']
                    dump(response_dir/'validation.json',validation);dump(response_dir/'metadata.json',row)
                    attempted.add(cid);save('running')
                    print(json.dumps({'case_id':cid,'status':row['status'],'flags':row['flags'],
                        'tokens':sum(u['total_tokens'] for u in row['usage'])},ensure_ascii=False),flush=True)
                    session_rows.append(row)
                    if quality_gate(session_rows if a.acknowledge_quality_review else summary['rows'])['blocked']:
                        summary['pause_reason']='recent_output_failure_ratio';save('paused_quality_review');return 2
                    if (i+1)%5==0:
                        batch_rows=[r for r in summary['rows'] if r['batch']==entry['batch']]
                        dump(out/'batches'/f"batch-{entry['batch']:03d}.json",{'batch':entry['batch'],
                            'case_ids':[r['case_id'] for r in batch_rows],'status':'processed',
                            'counts':dict(Counter(r['status'] for r in batch_rows))})
                status='completed' if len(summary['rows'])==500 else (
                    'awaiting_source_audit' if not checkpoint['first_batch_audited'] else 'paused_at_batch_boundary')
                save(status)
        except Exception as exc:
            summary['stop_error_type']=type(exc).__name__
            if isinstance(exc,RemoteModelError):summary['stop_reason']=str(exc)
            save('paused_service_health' if isinstance(exc,HealthCheckUnavailable) else 'stopped_requires_reconciliation')
        print(json.dumps({'status':summary['status'],'attempted':len(summary['rows']),
            'post_attempts':checkpoint['post_attempts'],'counts':summary['counts'],'usage':summary['reported_usage']},ensure_ascii=False))
        return 0 if summary['status'] in ('completed','awaiting_source_audit','paused_at_batch_boundary') else 2


if __name__=='__main__':raise SystemExit(main())
