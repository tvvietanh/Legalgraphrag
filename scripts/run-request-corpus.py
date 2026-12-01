"""Checkpointed corpus driver: materialize one small chunk, run it, then resume.

No model calls in prepare/plan/status/set-budget. Budget changes require an
explicit set-budget action and preserve all prior request accounting.
"""
import argparse
from contextlib import ExitStack,closing
import fcntl
import importlib.util
import json
import hashlib
import sqlite3
import shutil
import os
from datetime import datetime,timezone
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
prep=load('corpus_prepare',ROOT/'scripts/prepare-request-remaining.py')
runner=load('corpus_wave',ROOT/'scripts/run-request-probe-1000.py')
common=prep.common
from vnlegal.local_diagnostics import error_details


def lock_active(path):
    if not path.exists():return False
    with path.open('r') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);return False
        except BlockingIOError:return True


def diagnose(args):
    workspace=args.workspace.resolve();base=paths(workspace,args.name)
    manifest=common.read(workspace/'data/runs/kb-extraction-500-v001/manifest.json')
    ledger_path=prep.inside(workspace,manifest['ledger'])
    state=common.read(base/'state.json') if (base/'state.json').exists() else {}
    job=state.get('jobs',[None])[-1] if state.get('jobs') else None
    usage=shutil.disk_usage(ledger_path.parent);vfs=os.statvfs(ledger_path.parent)
    report={'captured_at':common.utc_now(),'model_api_called':False,
        'driver_active':lock_active(base/'driver.lock'),
        'shared_worker_active':lock_active(workspace/'data/runs/kb-extraction-500-v001/runner.lock'),
        'driver_status':state.get('status'),'current_job':job,
        'disk_free_bytes':usage.free,'disk_total_bytes':usage.total,'free_inodes':vfs.f_favail,
        'ledger':str(ledger_path.relative_to(workspace)),
        'ledger_write_access':os.access(ledger_path,os.W_OK),'ledger_directory_write_access':os.access(ledger_path.parent,os.W_OK)}
    if job:
        p=workspace/job['path']/'summary.json'
        if p.exists():
            summary=common.read(p)
            report['checkpoint']={k:summary.get(k) for k in ('status','processed_new_cases','responses_received_new_run',
                'in_flight_or_interrupted','updated_at','fatal_error_type','fatal_error_details')}
    try:
        with closing(sqlite3.connect(ledger_path.as_uri()+'?mode=ro',uri=True,timeout=3,isolation_level=None)) as db:
            report['journal_mode']=db.execute('PRAGMA journal_mode').fetchone()[0]
            report['quick_check']=[row[0] for row in db.execute('PRAGMA quick_check').fetchall()]
            report['token_limit']=db.execute('SELECT token_limit FROM settings WHERE id=1').fetchone()[0]
            report['accounted_tokens']=db.execute('SELECT COALESCE(SUM(charged),0) FROM requests').fetchone()[0]
    except sqlite3.Error as exc:report['database_error']=error_details(exc,workspace)
    folder=base/'diagnostics';folder.mkdir(parents=True,exist_ok=True)
    path=folder/('diagnose-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    common.dump(path,report)
    print(json.dumps({**report,'report':str(path.relative_to(workspace))},ensure_ascii=False,indent=2));return 0 if not report.get('database_error') and report.get('quick_check')==['ok'] else 2


def report_fatal(args,exc):
    details=error_details(exc,args.workspace);details['action']=args.action
    try:
        base=paths(args.workspace.resolve(),args.name);details['driver_active']=lock_active(base/'driver.lock')
        folder=base/'diagnostics';folder.mkdir(parents=True,exist_ok=True)
        path=folder/('fatal-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
        common.dump(path,details)
        suffix='; diagnostics: '+str(path.relative_to(args.workspace.resolve()))
    except Exception:suffix='; diagnostic file unavailable'
    code=details.get('sqlite_errorname')
    print('Corpus driver stopped: '+type(exc).__name__+(' ['+code+']' if code else '')+suffix+'; no automatic POST retry.',file=sys.stderr)


def configured_wave_size(args,state=None):
    explicit=getattr(args,'wave_size',None)
    if explicit is not None:return explicit
    if state and state.get('configuration'):return state['configuration'].get('wave_size',5)
    return 5


def configured_scheduling(args,state=None):
    return getattr(args,'scheduling',None) or (state or {}).get('configuration',{}).get('scheduling','waves')


def set_concurrency(args):
    size=getattr(args,'wave_size',None)
    if type(size) is not int or not 1<=size<=20:raise ValueError('Explicit --wave-size1..20 required')
    workspace=args.workspace.resolve();base=paths(workspace,args.name);state_path=base/'state.json'
    with ExitStack() as stack:
        for path in (base/'driver.lock',workspace/'data/runs/kb-extraction-500-v001/runner.lock'):
            lock=stack.enter_context(path.open('a'));fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        state=common.read(state_path);current=state['jobs'][-1] if state['jobs'] else None
        summary_path=workspace/current['path']/'summary.json' if current and current['status'] not in ('completed','abandoned_preparation') else None
        summary=common.read(summary_path) if summary_path and summary_path.exists() else None
        if summary_path and summary_path.exists():
            lock=stack.enter_context((summary_path.parent/'runner.lock').open('a'));fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        old=state['configuration']['wave_size']
        if old==size and (summary is None or summary['configuration']['wave_size']==size):
            print(json.dumps({'already_applied':True,'wave_size':size,'model_api_called':False},indent=2));return 0
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        backup=workspace/'data/backups/concurrency'/stamp;backup.mkdir(parents=True,exist_ok=False)
        (backup/'state.json').write_bytes(state_path.read_bytes())
        record={'old_wave_size':old,'new_wave_size':size,'delay_seconds':state['configuration']['delay_seconds'],
            'changed_at':common.utc_now(),'backup':str(backup.relative_to(workspace)),
            'reference':'Explicit user action set-concurrency --wave-size '+str(size),
            'model_api_called':False}
        if summary is not None:
            (backup/'job-summary.json').write_bytes(summary_path.read_bytes())
            row_hash=lambda rows:hashlib.sha256(json.dumps(rows,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
            before=row_hash(summary['rows'])
            summary.setdefault('configuration_changes',[]).append({**record,
                'effective_after_wave':summary['waves'][-1]['wave'] if summary['waves'] else 0,
                'old_wave_size':summary['configuration']['wave_size']})
            summary['configuration']['wave_size']=size
            summary['previous_status']=summary['status'];summary['status']='ready_to_resume'
            common.dump(summary_path,summary)
            if row_hash(common.read(summary_path)['rows'])!=before:raise ValueError('Response checkpoint rows changed')
            record['response_rows_sha256_unchanged']=before
            current['previous_status']=current['status'];current['status']='ready_to_resume'
        state.setdefault('configuration_changes',[]).append(record)
        state['configuration']['wave_size']=size;state['previous_status']=state['status'];state['status']='ready_to_resume'
        state['updated_at']=common.utc_now();common.dump(state_path,state)
        path=workspace/'data/receipts'/('concurrency-'+stamp+'.json');path.parent.mkdir(parents=True,exist_ok=True);common.dump(path,record)
        print(json.dumps(record,ensure_ascii=False,indent=2));return 0


def set_budget(args):
    total=getattr(args,'total_token_limit',None)
    if type(total) is not int or total<1:raise ValueError('Explicit positive --total-token-limit is required')
    workspace=args.workspace.resolve();base=paths(workspace,args.name);base.mkdir(parents=True,exist_ok=True)
    manifest=common.read(workspace/'data/runs/kb-extraction-500-v001/manifest.json')
    ledger_path=prep.inside(workspace,manifest['ledger'])
    with ExitStack() as stack:
        for path in (base/'driver.lock',workspace/'data/runs/kb-extraction-500-v001/runner.lock'):
            lock=stack.enter_context(path.open('a'));fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        limit,_=common.ledger_snapshot(ledger_path);ledger=runner.TokenLedger(ledger_path,limit=limit)
        if total<limit:raise ValueError('Refuse to lower or reset the cumulative limit')
        if total==limit:
            print(json.dumps({'already_applied':True,**ledger.status(),'model_api_called':False},indent=2));return 0
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        backup=workspace/'data/backups/token-ledger'/('before-'+str(total)+'-'+stamp+'.sqlite3')
        backup.parent.mkdir(parents=True,exist_ok=True)
        with backup.open('xb'):pass
        backup.chmod(0o600)
        def fingerprint(db):
            return hashlib.sha256(json.dumps(db.execute('SELECT * FROM requests ORDER BY id').fetchall(),
                ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        with sqlite3.connect(ledger_path.as_uri()+'?mode=ro',uri=True) as db,sqlite3.connect(backup) as target:
            before=fingerprint(db);db.backup(target)
            if fingerprint(target)!=before:raise ValueError('Backup verification failed')
        result=ledger.change_limit(total,'Explicit user-approved cumulative budget; set-budget --total-token-limit '+str(total))
        with sqlite3.connect(ledger_path.as_uri()+'?mode=ro',uri=True) as db:
            if fingerprint(db)!=before:raise ValueError('Request history changed during budget update')
        receipt={'old_total_limit':limit,'new_total_limit':total,'backup':str(backup.relative_to(workspace)),
            'backup_sha256':prep.file_sha(backup),'requests_fingerprint_unchanged':before,
            'applied_at':common.utc_now(),'model_api_called':False,**result}
        path=workspace/'data/receipts'/('token-budget-'+stamp+'.json');path.parent.mkdir(parents=True,exist_ok=True)
        common.dump(path,receipt)
        state_path=base/'state.json'
        if state_path.exists():
            state=common.read(state_path)
            if state.get('status')=='budget_exhausted':
                state.update(status='ready_to_resume',previous_status='budget_exhausted',
                    budget_update_receipt=str(path.relative_to(workspace)),updated_at=common.utc_now())
                if state['jobs'] and state['jobs'][-1].get('status')=='budget_exhausted':
                    state['jobs'][-1].update(status='ready_to_resume',previous_status='budget_exhausted')
                common.dump(state_path,state)
        print(json.dumps(receipt,ensure_ascii=False,indent=2));return 0


def paths(workspace,name):
    if not name or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789-' for c in name):
        raise ValueError('Use lowercase alphanumeric/hyphen run names')
    return workspace/'data/runs'/name


def initialize(args,release_factory=prep.CompactRelease):
    workspace=args.workspace.resolve();base=paths(workspace,args.name)
    manifest_path=base/'scope.json';ids_path=base/'scope-case-ids.txt'
    if manifest_path.exists():
        manifest=common.read(manifest_path)
        if prep.file_sha(ids_path)!=manifest['ids_sha256']:raise ValueError('Scope index changed')
        return manifest
    if ids_path.exists():raise FileExistsError('Unfinished scope index; do not overwrite')
    release=release_factory(workspace);identifiers=[];seen=set()
    for name in sorted(release.manifest['files']):
        if name.startswith('cases/') and name.endswith('/cases.json'):
            for row in release.rows(name):
                cid=row['case_id']
                if cid in seen:raise ValueError('Duplicate corpus case ID')
                seen.add(cid);identifiers.append(cid)
    expected=release.manifest['scope']['case_records']
    if len(identifiers)!=expected:raise ValueError('Pinned corpus count mismatch')
    base.mkdir(parents=True,exist_ok=True)
    with ids_path.open('x') as f:f.write('\n'.join(identifiers)+'\n')
    manifest={'scope':'All case IDs in the pinned compact release','cases':len(identifiers),
        'ids_sha256':prep.file_sha(ids_path),'release_manifest_sha256':prep.file_sha(release.base/'release-manifest.json'),
        'model':common.read(workspace/'data/runs/kb-extraction-500-v001/manifest.json')['model'],
        'created_at':common.utc_now(),'model_api_called':False}
    common.dump(manifest_path,manifest);return manifest


def coverage(args,state=None):
    workspace=args.workspace.resolve();base=paths(workspace,args.name);manifest=common.read(base/'scope.json')
    if prep.file_sha(base/'scope-case-ids.txt')!=manifest['ids_sha256']:raise ValueError('Scope index changed')
    identifiers=prep.case_ids(base/'scope-case-ids.txt');requested=set(identifiers)
    if len(identifiers)!=manifest['cases']:raise ValueError('Scope count changed')
    attempted,_,_=prep.history(workspace,require_settled=False)
    if state is None:state=common.read(base/'state.json') if (base/'state.json').exists() else {'jobs':[]}
    blocked=set()
    for job in state['jobs']:
        path=workspace/job['path']/'input-cohort/input-blocked.jsonl'
        job_manifest=path.parent/'manifest.json'
        if path.exists() and job_manifest.exists():
            if prep.file_sha(path)!=common.read(job_manifest)['input_blocked_sha256']:
                raise ValueError('Blocked-input inventory changed')
            blocked.update(row['case_id'] for row in map(json.loads,path.read_text().splitlines()))
    done=requested&attempted;blocked=(blocked&requested)-done
    remaining=[cid for cid in identifiers if cid not in done and cid not in blocked]
    old=common.read(workspace/'data/runs/kb-extraction-500-v001/manifest.json')
    limit,ledger=common.ledger_snapshot(prep.inside(workspace,old['ledger']))
    result={'scope_cases':len(identifiers),'cases_previously_recorded':len(done),'input_blocked_pending_later_work':len(blocked),
        'not_yet_attempted_or_classified':len(remaining),'shared_token_limit':limit,
        'shared_accounted_tokens':sum(r['charged'] for r in ledger.values()),
        'shared_tokens_remaining':limit-sum(r['charged'] for r in ledger.values()),
        'chunk_size':args.chunk_size,'max_parallel_requests':configured_wave_size(args,state),'seconds_between_completed_waves':2,
        'automatic_post_retry':False,'model_api_called_by_plan':False}
    if configured_scheduling(args,state)=='rolling':
        result.update(scheduling='rolling',seconds_between_completed_waves=None,seconds_after_each_slot_completion=2)
    assert len(done)+len(blocked)+len(remaining)==len(identifiers)
    maximum=getattr(args,'max_cases',None)
    if maximum is not None:
        if type(maximum) is not int or maximum<1:raise ValueError('Positive maximum case count required')
        result.update(case_limit=maximum,cases_remaining_until_limit=max(0,maximum-len(done)))
    return result,remaining


def execute(args,release_factory=prep.CompactRelease,prepare_fn=prep.prepare,run_fn=runner.execute):
    workspace=args.workspace.resolve();base=paths(workspace,args.name)
    case_limit=getattr(args,'max_cases',None)
    if case_limit is not None and (type(case_limit) is not int or case_limit<1):
        raise ValueError('Positive maximum case count required')
    if args.action=='diagnose':return diagnose(args)
    if args.action=='set-budget':return set_budget(args)
    if args.action=='set-concurrency':return set_concurrency(args)
    if args.action=='prepare':
        scope=initialize(args,release_factory)
        result,_=coverage(args)
        print(json.dumps({'scope':scope,'plan':result},ensure_ascii=False,indent=2));return 0
    if not (base/'scope.json').exists():raise ValueError('Run prepare first to pin the complete corpus ID list')
    state_path=base/'state.json'
    state=common.read(state_path) if state_path.exists() else {'status':'prepared','jobs':[],'started_at':common.utc_now(),
        'configuration':{'chunk_size':args.chunk_size,'timeout':300,'wave_size':configured_wave_size(args),'delay_seconds':2,'budget_per_chunk':10000000}}
    wave_size=configured_wave_size(args,state)
    expected={'chunk_size':args.chunk_size,'timeout':300,'wave_size':wave_size,'delay_seconds':2,'budget_per_chunk':10000000}
    scheduling=configured_scheduling(args,state)
    if scheduling=='rolling':expected['scheduling']='rolling'
    if not state_path.exists() and scheduling=='rolling':state['configuration']['scheduling']='rolling'
    if state['configuration']!=expected:raise ValueError('Resume using the original chunk size')
    if args.action in ('plan','status'):
        result,_=coverage(args,state)
        active=False
        if (base/'driver.lock').exists():
            with (base/'driver.lock').open() as lock:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:active=True
        print(json.dumps({'status':state['status'],'driver_active':active,'current_job':state['jobs'][-1] if state['jobs'] else None,'plan':result},ensure_ascii=False,indent=2));return 0
    # Portable assignments have independent ledgers on other machines. A local
    # lock cannot protect them; the original full-scope driver must stay stopped
    # until those claims have been explicitly reconciled/released centrally.
    registry=workspace/'data/distributed/assignments-v001.json'
    if registry.exists():
        allocations=common.read(registry).get('allocations',[])
        if any(a.get('status')!='released_after_reconciliation' for a in allocations):
            print(json.dumps({'status':'distributed_assignments_active','generation_called':False,
                'reason':'Use the assigned worker packages; reconcile both workers before resuming the full-scope driver.'},indent=2))
            return 2
    with (base/'driver.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        state=common.read(state_path) if state_path.exists() else state
        if state['configuration']!=expected:raise ValueError('Configuration changed')
        def save(status):
            if case_limit is not None:state['runtime_case_limit']=case_limit
            state['status']=status;state['updated_at']=common.utc_now();common.dump(state_path,state)
        while True:
            if (base/'stop-requested.json').exists():save('operator_stopped');return 2
            plan,pending=coverage(args,state)
            if case_limit is not None and plan['cases_previously_recorded']>=case_limit:
                save('case_limit_reached');return 0
            current=state['jobs'][-1] if state['jobs'] and state['jobs'][-1]['status'] not in ('completed','abandoned_preparation') else None
            if current is None and not pending:
                save('completed_ready_scope' if plan['input_blocked_pending_later_work'] else 'completed_scope')
                print(json.dumps({'status':state['status'],'coverage':plan},ensure_ascii=False,indent=2));return 0
            if plan['shared_tokens_remaining']<=0:save('budget_exhausted');return 2
            if current is None:
                number=len(state['jobs'])+1;job_dir=paths(workspace,args.name+'-job-'+str(number).zfill(5))
                if job_dir.exists():raise FileExistsError('Unexpected existing job directory; do not overwrite')
                job_dir.mkdir();case_file=job_dir/'case-list.txt'
                size=args.chunk_size if case_limit is None else min(args.chunk_size,case_limit-plan['cases_previously_recorded'])
                with case_file.open('x') as f:f.write('\n'.join(pending[:size])+'\n')
                current={'number':number,'path':str(job_dir.relative_to(workspace)),'status':'preparing',
                    'case_list':str(case_file.relative_to(workspace)),'case_list_sha256':prep.file_sha(case_file)}
                state['jobs'].append(current);save('preparing')
                prepare_args=argparse.Namespace(workspace=workspace,case_list=current['case_list'],output_dir=current['path'])
                prepare_fn(prepare_args,release_factory)
                current['status']='prepared';save('running')
            job_dir=workspace/current['path']
            if prep.file_sha(workspace/current['case_list'])!=current['case_list_sha256']:raise ValueError('Chunk ID list changed')
            if not (job_dir/'input-cohort/manifest.json').exists():
                # No worker can POST without this manifest. Preserve partial
                # preparation, then create a new chunk on the next iteration.
                current['status']='abandoned_preparation';save('prepared');continue
            pinned=common.read(base/'scope.json');job_manifest=common.read(job_dir/'input-cohort/manifest.json')
            if (job_manifest['release_manifest_sha256']!=pinned['release_manifest_sha256']
                    or job_manifest['model']!=pinned['model']):
                raise ValueError('Corpus source/model changed; do not mix versions')
            wave_args=argparse.Namespace(workspace=workspace,output_dir=current['path'],wave_size=wave_size,delay_seconds=2,
                timeout=300,max_accounted_tokens=10000000,stop_new_at='',run=True,status=False,
                external_stop_file=str((base/'stop-requested.json').relative_to(workspace)))
            wave_args.scheduling=scheduling
            if case_limit is not None:
                wave_args.max_new_cases=max(0,case_limit-plan['cases_previously_recorded'])
            current['status']='running';save('running')
            code=run_fn(wave_args)
            summary_path=job_dir/'summary.json'
            summary=common.read(summary_path) if summary_path.exists() else {}
            current['status']=summary.get('status','worker_stopped')
            if code!=0:save(current['status']);return code
            if current['status']=='case_limit_reached':save('case_limit_reached');return 0
            current['status']='completed';save('running')
            # Next chunk is prepared only after the current one completes. All
            # prior outcomes are re-read, so a completed/uncertain case is skipped.


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','plan','run','status','diagnose','set-budget','set-concurrency'])
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--name',default='request-corpus-v001')
    parser.add_argument('--chunk-size',type=int,default=500,choices=range(1,1001))
    parser.add_argument('--wave-size',type=int,choices=range(1,21),help='Default: reuse stored concurrency; set-concurrency changes an existing stopped run')
    parser.add_argument('--scheduling',choices=('waves','rolling'),help='Reuse the pinned scheduling policy by default')
    parser.add_argument('--max-cases',type=int,help='Stop at this many unique recorded cases in this worker scope, including previous attempts')
    parser.add_argument('--total-token-limit',type=int,help='Only set-budget: explicit cumulative local cap; never a top-up/reset')
    args=parser.parse_args()
    try:return execute(args)
    except BlockingIOError:print('Runner khác đang hoạt động; không mở thêm worker.',file=sys.stderr);return 2
    except KeyboardInterrupt:print('Đã ngắt điều phối; chạy lại cùng lệnh để tiếp tục an toàn.',file=sys.stderr);return 2
    except Exception as exc:report_fatal(args,exc);return 2


if __name__=='__main__':raise SystemExit(main())
