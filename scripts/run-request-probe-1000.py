"""Run the remaining cases toward1000, in waves of5; no paid calls by default."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import ExitStack
from datetime import datetime, timezone
import fcntl
import hashlib
import heapq
import importlib.util
import json
import math
from pathlib import Path
import signal
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('probe_common', ROOT / 'scripts/run-request-probe-50.py')
common = importlib.util.module_from_spec(spec)
spec.loader.exec_module(common)
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel, RemoteModelError, configured_credentials, strict_json
from vnlegal.datasets import inside, sha256
from vnlegal.extraction_batch import quality
from vnlegal.token_budget import BudgetedModel, TokenLedger
from vnlegal.request_recovery import completed_response, provider_stop_reason
from vnlegal.local_diagnostics import error_details


def load_inputs(workspace, run_dir):
    source = run_dir / 'input-cohort'
    manifest = common.read(source / 'manifest.json')
    if sha256(source / 'selection.jsonl') != manifest['selection_sha256']:
        raise ValueError('Changed prepared selection')
    entries = [strict_json(line) for line in (source / 'selection.jsonl').read_text().splitlines()]
    if (len(entries) != manifest['count'] or len({e['case_id'] for e in entries}) != len(entries)
            or manifest['count'] + manifest['baseline_unique_cases'] != manifest['cumulative_target']
            or any(e['status'] != 'ready' for e in entries)):
        raise ValueError('Invalid prepared cohort scope')
    baseline = set(manifest['baseline_case_ids'])
    if baseline.intersection(e['case_id'] for e in entries):
        raise ValueError('A baseline case was selected again')
    for item in manifest['baseline']:
        if sha256(inside(workspace, item['path'])) != item['sha256']:
            raise ValueError('Baseline changed; do not silently reinterpret cumulative target')
    return manifest, entries


def configuration(args, manifest):
    config = {'model': manifest['model'], 'selection_sha256': manifest['selection_sha256'],
            'cumulative_target': manifest['cumulative_target'], 'baseline_cases': manifest['baseline_unique_cases'],
            'target_new_cases': manifest['count'], 'wave_size': args.wave_size,
            'delay_between_completed_waves_seconds': args.delay_seconds,
            'timeout_seconds': args.timeout, 'stop_new_at': args.stop_new_at,
            'max_accounted_tokens_new_run': args.max_accounted_tokens,
            'output_cap': common.OUTPUT_CAP, 'max_input_bytes': 50000,
            'stream': True, 'connection_family': 'ipv4', 'automatic_post_retry': False,
            'wave_policy': 'Wait for every request in the wave to finish or fail, then sleep before the next wave.'}
    mode=getattr(args,'scheduling','waves')
    if mode not in ('waves','rolling'):raise ValueError('Unknown scheduling mode')
    if mode=='rolling':
        config.update(scheduling='rolling',delay_between_completed_waves_seconds=None,
            delay_after_slot_completion_seconds=args.delay_seconds,
            wave_policy='Refill each free slot after its delay; honor a global provider cooldown.')
    return config


def rolling(args,workspace,run_dir,manifest,summary,ledger,todo,pool,save,stopped,case_cap_truncated):
    """Bound in-flight requests and persist each admission before any POST."""
    free=[(0,slot) for slot in range(args.wave_size)];heapq.heapify(free)
    futures={};halt=None;cursor=0;cooldown=0
    def retry_delay(row):
        failure=row.get('failure_details') or {}
        retry=failure.get('response_headers',{}).get('retry_after_seconds')
        return max(0,float(retry)) if retry is not None else (60 if failure.get('http_status')==429 else 0)
    # Keep cooldowns across restarts, including the old wave scheduler.
    for row in summary['rows']:
        if row.get('finished_at'):
            remaining=retry_delay(row)-(datetime.now(timezone.utc)-datetime.fromisoformat(row['finished_at'])).total_seconds()
            cooldown=max(cooldown,time.monotonic()+max(0,remaining))
    while cursor<len(todo) or futures:
        halt=halt or stopped()
        if futures:
            finished,_=wait(futures,timeout=.1,return_when=FIRST_COMPLETED)
            for future in finished:
                index,slot,identifier,reservation,dispatch=futures.pop(future)
                try:summary['rows'][index]=future.result()
                except Exception as exc:
                    halt='storage_or_worker_error';summary['fatal_error_type']=type(exc).__name__
                    summary['fatal_error_details']=error_details(exc,workspace)
                row=summary['rows'][index]
                dispatch.update(status='finished' if row['status']!='requesting' else 'interrupted',finished_at=common.utc_now())
                dispatch['seconds']=(datetime.fromisoformat(dispatch['finished_at'])-datetime.fromisoformat(dispatch['started_at'])).total_seconds()
                cooldown=max(cooldown,time.monotonic()+retry_delay(row))
                heapq.heappush(free,(time.monotonic()+args.delay_seconds,slot))
                halt=halt or row.get('provider_stop_reason')
                save('running')
                print(json.dumps({'event':'request_finished','scheduling':'rolling','case_id':row['case_id'],
                    'status':row['status'],'seconds':row.get('seconds'),
                    'http_status':(row.get('failure_details') or {}).get('http_status'),
                    'provider_stop_reason':row.get('provider_stop_reason'),
                    'in_flight':len(futures),'max_parallel_requests':args.wave_size,
                    'shared_tokens_remaining':ledger.status()['remaining']},ensure_ascii=False),flush=True)
        if halt:
            if futures:continue
            save(halt);return 2
        admitted=False;budget_wait=False
        while cursor<len(todo) and free and max(free[0][0],cooldown)<=time.monotonic():
            reason=stopped()
            if reason:halt=reason;break
            entry=todo[cursor];path=inside(workspace,entry['request'])
            try:
                if sha256(path)!=entry['request_sha256']:raise ValueError('Changed request')
                identifier,_,reservation=common.fingerprint(manifest['model'],common.read(path))
            except (ValueError,KeyError,OSError):
                identifier=hashlib.sha256(('invalid-input:'+entry['case_id']).encode()).hexdigest();reservation=0
            _,snapshot=common.ledger_snapshot(ledger.path);refresh(summary,snapshot)
            if identifier in snapshot:reservation=0
            # Submitted workers may not have reserved yet. Count those holds too.
            outstanding=sum(item[3] for item in futures.values() if item[2] not in snapshot)
            if (summary['accounted_tokens_new_run']+outstanding+reservation>args.max_accounted_tokens
                    or ledger.status()['remaining']<outstanding+reservation):
                budget_wait=True;break
            _,slot=heapq.heappop(free)
            number=len(summary['waves'])+1
            dispatch={'wave':number,'started_at':common.utc_now(),'cases':1,'slot':slot,
                'max_parallel_requests':args.wave_size,'scheduling':'rolling','status':'running'}
            summary['waves'].append(dispatch)
            folder=run_dir/'responses'/identifier;folder.mkdir(parents=True,exist_ok=True)
            row={'case_id':entry['case_id'],'request_id':identifier,'wave':number,'slot':slot,
                'status':'requesting','started_at':common.utc_now(),'response_received':False,
                'post_attempted':False,'usage':[],'artifact_dir':str(folder.relative_to(workspace))}
            index=len(summary['rows']);summary['rows'].append(row);save('running')
            future=pool.submit(process_case,entry,row,workspace,run_dir,manifest['model'],ledger,args.timeout)
            futures[future]=(index,slot,identifier,reservation,dispatch)
            cursor+=1;admitted=True
            print(json.dumps({'event':'request_started','scheduling':'rolling','case_id':row['case_id'],
                'slot':slot,'in_flight':len(futures),'max_parallel_requests':args.wave_size},ensure_ascii=False),flush=True)
        if budget_wait and not futures:
            save('budget_exhausted');return 2
        if not futures and not admitted and cursor<len(todo):time.sleep(.1)
    save('case_limit_reached' if case_cap_truncated else ('completed' if len(summary['rows'])==manifest['count'] else 'input_exhausted'))
    return 0 if case_cap_truncated or len(summary['rows'])==manifest['count'] else 2


def refresh(summary, snapshot):
    rows = summary['rows'];baseline = summary['configuration']['baseline_cases']
    summary['selected_new_cases'] = len(rows)
    summary['processed_new_cases'] = sum(r['status'] != 'requesting' for r in rows)
    summary['cumulative_cases_recorded'] = baseline + summary['processed_new_cases']
    summary['in_flight_or_interrupted'] = sum(r['status'] == 'requesting' for r in rows)
    summary['responses_received_new_run'] = sum(r.get('response_received', False) for r in rows)
    summary['responses_recovered_offline'] = sum(bool(r.get('recovery')) for r in rows)
    summary['post_attempts_new_run'] = sum(r.get('post_attempted', False) for r in rows)
    summary['counts'] = dict(Counter(r['status'] for r in rows))
    summary['accounted_tokens_new_run'] = sum(snapshot.get(r['request_id'], {}).get('charged', 0) for r in rows)
    summary['reported_usage_new_run'] = {k: sum(u[k] for r in rows for u in r.get('usage', []))
                                        for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')}
    summary['updated_at'] = common.utc_now()


def recover_saved_case(entry,pending,workspace,model,ledger):
    folder=inside(workspace,pending['artifact_dir']);identifier=pending['request_id']
    cache=workspace/'data/runs/kb-autonomous-v001/responses'/(identifier+'.json')
    evidence=completed_response(folder,cache,model,identifier)
    if evidence is None:return None
    ledger.reconcile_saved_response(identifier,evidence['usage'],evidence['sha256'])
    recovery={'kind':evidence['kind'],'source':str(Path(evidence['source']).relative_to(workspace)),
        'source_sha256':evidence['sha256'],'recovered_at':common.utc_now(),'model_api_called':False}
    metadata_path=folder/'metadata.json'
    if metadata_path.exists():
        try:saved=common.read(metadata_path)
        except (ValueError,TypeError):saved={}
        if (saved.get('request_id')==identifier and saved.get('case_id')==pending['case_id']
                and saved.get('response_received') and saved.get('status') not in ('requesting','request_uncertain')
                and saved.get('usage')==[evidence['usage']] and (folder/'validation.json').exists()):
            saved.update(wave=pending['wave'],artifact_dir=pending['artifact_dir'],recovery=recovery)
            common.dump(folder/'recovery.json',recovery)
            return saved
    row=dict(pending)
    row.update(response_received=True,post_attempted=True,usage=[evidence['usage']],
        provider_metadata=evidence['provider_metadata'],transport=evidence['transport'],
        finished_at=common.utc_now(),seconds=evidence['transport'].get('total_seconds'),recovery=recovery)
    if not (folder/'raw-content.txt').exists():(folder/'raw-content.txt').write_text(evidence['raw_content'])
    try:
        if evidence['provider_metadata'][-1]['finish_reason']!='stop':
            validation={'status':'incomplete_output','flags':[],'verified':False}
        else:
            mapping_path=inside(workspace,entry['request']).parent/'source-map.json'
            source_path=inside(workspace,entry['source']['uri'])
            if sha256(mapping_path)!=entry['source_map_sha256'] or sha256(source_path)!=entry['source']['sha256']:
                raise ValueError('Changed source during recovery')
            parsed=strict_json(evidence['raw_content'])
            output=folder/('recovered-output.json' if (folder/'output.json').exists() else 'output.json')
            common.dump(output,parsed);row['recovered_output_file']=output.name
            validation=quality(parsed,common.read(mapping_path)['bundle'],source_path.read_text(),row['case_id'])
        row['status']=validation['status'];row['flags']=sorted({f['label'] for f in validation.get('flags',[])})
    except OSError:raise
    except Exception as exc:
        row['status']='parse_or_validation_error'
        validation={'status':row['status'],'flags':[],'verified':False,'error_type':type(exc).__name__}
    validation_path=folder/('recovered-validation.json' if (folder/'validation.json').exists() else 'validation.json')
    common.dump(validation_path,validation)
    common.dump(folder/'recovered-metadata.json',row);common.dump(folder/'recovery.json',recovery)
    return row


def process_case(entry, pending, workspace, run_dir, model, ledger, timeout):
    # Workers own separate dictionaries/files; only the coordinator writes summary.
    row = dict(pending);folder = inside(workspace, row['artifact_dir'])
    row['started_at'] = common.utc_now()
    def persist(validation):
        common.dump(folder / 'validation.json', validation)
        common.dump(folder / 'metadata.json', row)
        return row
    cache=workspace/'data/runs/kb-autonomous-v001/responses'/(row['request_id']+'.json')
    if ledger.request_status(row['request_id']) or cache.exists() or any(folder.iterdir()):
        recovered=recover_saved_case(entry,row,workspace,model,ledger)
        if recovered:return recovered
        # A prior unknown outcome or orphan artifact must never trigger a POST.
        row.update(status='request_uncertain',error_type='AlreadyAttempted',
            error_reason='No provably complete saved response; kept for later reconciliation',
            post_attempted=ledger.request_status(row['request_id']) is not None,finished_at=common.utc_now())
        common.dump(folder/'resume-quarantine.json',row)
        return row
    try:
        path = inside(workspace, entry['request']);mapping_path = path.parent / 'source-map.json'
        source_path = inside(workspace, entry['source']['uri'])
        if (sha256(path) != entry['request_sha256'] or sha256(mapping_path) != entry['source_map_sha256']
                or sha256(source_path) != entry['source']['sha256']):
            raise ValueError('Changed pinned input')
        request = common.read(path);mapping = common.read(mapping_path);text = source_path.read_text()
        identifier, payload, _ = common.fingerprint(model, request)
        if identifier != row['request_id']:
            raise ValueError('Changed request identity')
    except (ValueError, KeyError, OSError) as exc:
        row.update(status='input_error', error_type=type(exc).__name__, finished_at=common.utc_now())
        return persist({'status': row['status'], 'verified': False, 'flags': []})
    client = OpenAICompatibleJsonModel(model, allow_paid_api=True, max_calls=1, max_input_bytes=50000,
        max_output_tokens=common.OUTPUT_CAP, timeout=timeout, warn_on_output_cap=True,
        connection_family='ipv4', stream=True)
    adapter = common.RecordingAdapter(client, folder);started = time.monotonic()
    try:
        result = BudgetedModel(adapter, ledger, workspace / 'data/runs/kb-autonomous-v001/responses').generate_json(request['role'], payload)
        row['response_received'] = True
    except OSError:
        raise  # Persistence failure: coordinator drains the wave, then stops.
    except Exception as exc:
        row.update(status='request_uncertain', error_type=type(exc).__name__, failure_details=client.last_failure)
        if isinstance(exc,sqlite3.Error):row['local_error_details']=error_details(exc,workspace)
        if isinstance(exc, RemoteModelError):row['error_reason'] = str(exc)
        reason=provider_stop_reason(client.last_http_error)
        if reason:row['provider_stop_reason']=reason
    finally:
        row.update(seconds=round(time.monotonic()-started, 3), finished_at=common.utc_now(),
            post_attempted=bool(client.calls_started), usage=client.usage,
            provider_metadata=client.response_metadata, transport=client.transport_metadata,
            wire_timing=adapter.timing())
    if row['response_received']:
        try:
            if client.response_metadata[-1]['finish_reason'] != 'stop':
                validation = {'status': 'incomplete_output', 'flags': [], 'verified': False}
            else:
                parsed = strict_json(result['raw_content']);common.dump(folder / 'output.json', parsed)
                validation = quality(parsed, mapping['bundle'], text, row['case_id'])
            row['status'] = validation['status']
            row['flags'] = sorted({f['label'] for f in validation.get('flags', [])})
        except OSError:
            raise
        except Exception as exc:
            row.update(status='parse_or_validation_error', validation_error_type=type(exc).__name__)
            validation = {'status': row['status'], 'verified': False, 'flags': [], 'error_type': type(exc).__name__}
    else:
        validation = {'status': row['status'], 'verified': False, 'flags': []}
    return persist(validation)


def execute(args):
    workspace=args.workspace.resolve();run_dir=inside(workspace,args.output_dir)
    manifest,entries=load_inputs(workspace,run_dir);config=configuration(args,manifest)
    summary_path=run_dir/'summary.json';ledger_path=inside(workspace,manifest['ledger'])
    def initial():return {'status':'prepared','started_at':common.utc_now(),'configuration':config,
        'baseline':manifest['baseline'],'rows':[],'waves':[]}
    summary=common.read(summary_path) if summary_path.exists() else initial()
    if not args.status and summary['configuration']!=config:
        raise ValueError('Configuration changed; resume with original arguments')
    limit,snapshot=common.ledger_snapshot(ledger_path);refresh(summary,snapshot)
    def plan():
        return {'generation_called':False,'configuration':summary['configuration'],
            'baseline_cases':manifest['baseline_unique_cases'],'target_new_cases':manifest['count'],
            'processed_new_cases':summary['processed_new_cases'],'cumulative_cases_recorded':summary['cumulative_cases_recorded'],
            'remaining_new_cases':manifest['count']-len(summary['rows']),
            'shared_tokens_remaining':limit-sum(r['charged'] for r in snapshot.values()),
            'accounted_tokens_new_run':summary['accounted_tokens_new_run'],'output_directory':str(run_dir)}
    if args.status:
        active=False
        if (run_dir/'runner.lock').exists():
            with (run_dir/'runner.lock').open() as lock:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:active=True
        print(json.dumps({**summary,'rows':None,'runner_active':active,'generation_called':False},ensure_ascii=False,indent=2));return 0
    if not args.run:
        print(json.dumps(plan(),ensure_ascii=False,indent=2));return 0
    with ExitStack() as stack:
        for path in (workspace/'data/runs/kb-extraction-500-v001/runner.lock',run_dir/'runner.lock'):
            lock=stack.enter_context(path.open('a'));fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        manifest,entries=load_inputs(workspace,run_dir)
        summary=common.read(summary_path) if summary_path.exists() else initial()
        if summary['configuration']!=config:raise ValueError('Configuration changed')
        ledger=TokenLedger(ledger_path,limit=limit)
        _,snapshot=common.ledger_snapshot(ledger_path)
        by_case={e['case_id']:e for e in entries}
        for index,row in enumerate(summary['rows']):
            if row['status'] in ('requesting','request_uncertain'):
                recovered=recover_saved_case(by_case[row['case_id']],row,workspace,manifest['model'],ledger)
                if recovered:
                    summary['rows'][index]=recovered;continue
            if row['status']=='requesting':
                row.update(status='request_uncertain',response_received=False,
                    post_attempted=row.get('post_attempted',False) or row['request_id'] in snapshot,
                    error_type='InterruptedAttempt',error_reason='Unknown outcome; never resend automatically')
                common.dump(inside(workspace,row['artifact_dir'])/'metadata.json',row)
        def save(status):
            nonlocal snapshot
            _,snapshot=common.ledger_snapshot(ledger_path);summary['status']=status;refresh(summary,snapshot)
            common.dump(summary_path,summary)
            common.dump(run_dir/'error-batch.json',{'resend_allowed':False,
                'request_errors':[r for r in summary['rows'] if r['status']=='request_uncertain'],
                'quality_errors':[r for r in summary['rows'] if r.get('response_received') and r['status']!='technical_pass'],
                'input_errors':[r for r in summary['rows'] if r['status']=='input_error']})
        save('running')
        if len(summary['rows'])>=manifest['count']:save('completed');return 0
        stop={'requested':False}
        def mark_stop(signum,frame):stop['requested']=True
        for signum in (signal.SIGINT,signal.SIGTERM):
            previous=signal.signal(signum,mark_stop);stack.callback(signal.signal,signum,previous)
        cutoff=datetime.fromisoformat(args.stop_new_at) if args.stop_new_at else None
        def stopped():
            extra_stop=getattr(args,'external_stop_file',None)
            if (stop['requested'] or (run_dir/'stop-requested.json').exists()
                    or (extra_stop and inside(workspace,extra_stop).exists())):return 'operator_stopped'
            if cutoff and datetime.now(timezone.utc)>=cutoff:return 'time_window_closed'
            return None
        reason=stopped()
        if reason:save(reason);return 2
        max_new=getattr(args,'max_new_cases',None)
        if max_new is not None and (type(max_new) is not int or max_new<0):
            raise ValueError('Nonnegative new-case cap required')
        if max_new==0:save('case_limit_reached');return 0
        # No credentials loaded for an expired window or a completed run.
        stack.enter_context(configured_credentials(workspace,{},'Others/config/xai247.credentials.local.json'))
        completed_ids={r['case_id'] for r in summary['rows']};todo=[e for e in entries if e['case_id'] not in completed_ids]
        case_cap_truncated=max_new is not None and max_new<len(todo)
        if max_new is not None:todo=todo[:max_new]
        pool=stack.enter_context(ThreadPoolExecutor(max_workers=args.wave_size))
        if getattr(args,'scheduling','waves')=='rolling':
            return rolling(args,workspace,run_dir,manifest,summary,ledger,todo,pool,save,stopped,case_cap_truncated)
        while todo:
            reason=stopped()
            if reason:save(reason);return 2
            # Preserve cooldown on resume; waves are never overlapped.
            if summary['waves']:
                last=summary['waves'][-1]
                finished=last.get('finished_at') or max((r.get('finished_at',r['started_at']) for r in summary['rows'] if r['wave']==last['wave']),default=last['started_at'])
                delay=args.delay_seconds
                for row in summary['rows']:
                    if row['wave']==last['wave']:
                        failure=row.get('failure_details') or {};retry=failure.get('response_headers',{}).get('retry_after_seconds')
                        if retry is not None:delay=max(delay,retry)
                        elif failure.get('http_status')==429:delay=max(delay,60)
                remaining=max(0,delay-(datetime.now(timezone.utc)-datetime.fromisoformat(finished)).total_seconds())
                while remaining>0:
                    reason=stopped()
                    if reason:save(reason);return 2
                    interval=min(1,remaining);time.sleep(interval);remaining-=interval
            reason=stopped()
            if reason:save(reason);return 2
            wave_entries=todo[:args.wave_size];admitted=[];reserved_for_wave=0;budget_stop=False
            _,snapshot=common.ledger_snapshot(ledger_path);refresh(summary,snapshot)
            for entry in wave_entries:
                path=inside(workspace,entry['request'])
                try:
                    if sha256(path)!=entry['request_sha256']:raise ValueError('Changed request')
                    identifier,_,reservation=common.fingerprint(manifest['model'],common.read(path))
                except (ValueError,KeyError,OSError):
                    identifier=hashlib.sha256(('invalid-input:'+entry['case_id']).encode()).hexdigest();reservation=0
                if identifier in snapshot:
                    # Worker recovers the existing result or quarantines it;
                    # no second reservation/POST, and other cases can continue.
                    reservation=0
                if (summary['accounted_tokens_new_run']+reserved_for_wave+reservation>args.max_accounted_tokens
                        or ledger.status()['remaining']<reserved_for_wave+reservation):
                    budget_stop=True;break
                reserved_for_wave+=reservation;admitted.append((entry,identifier))
            if not admitted:
                save('budget_exhausted')
                print(json.dumps({'status':'budget_exhausted','shared_tokens_remaining':ledger.status()['remaining'],
                    'message':'No request fits remaining token reservation; no POST sent.'}),flush=True)
                return 2
            number=len(summary['waves'])+1;wave={'wave':number,'started_at':common.utc_now(),'cases':len(admitted),
                'max_parallel_requests':args.wave_size,'status':'running'}
            summary['waves'].append(wave);pending=[]
            for entry,identifier in admitted:
                folder=run_dir/'responses'/identifier;folder.mkdir(parents=True,exist_ok=True)
                row={'case_id':entry['case_id'],'request_id':identifier,'wave':number,'status':'requesting',
                    'started_at':common.utc_now(),'response_received':False,'post_attempted':False,'usage':[],
                    'artifact_dir':str(folder.relative_to(workspace))}
                index=len(summary['rows']);summary['rows'].append(row);pending.append((entry,row,index))
            save('running')  # Persist every ID before any worker can POST.
            print(json.dumps({'event':'wave_started','wave':number,'requests':len(admitted),
                'max_parallel_requests':args.wave_size,'delay_after_completed_wave_seconds':args.delay_seconds},ensure_ascii=False),flush=True)
            futures={pool.submit(process_case,entry,row,workspace,run_dir,manifest['model'],ledger,args.timeout):index for entry,row,index in pending}
            fatal=False
            while futures:
                finished,_=wait(futures,timeout=1,return_when=FIRST_COMPLETED)
                for future in finished:
                    index=futures.pop(future)
                    try:summary['rows'][index]=future.result()
                    except Exception as exc:
                        fatal=True;summary['fatal_error_type']=type(exc).__name__
                        summary['fatal_error_details']=error_details(exc,workspace)
                        # Keep requesting and all ledger holds for safe recovery.
                    save('running')
                    row=summary['rows'][index]
                    print(json.dumps({'wave':number,'case_id':row['case_id'],'status':row['status'],
                        'new_cases_finished':summary['processed_new_cases'],'cumulative_cases':summary['cumulative_cases_recorded'],
                        'responses_received_new_run':summary['responses_received_new_run'],'seconds':row.get('seconds'),
                        'http_status':(row.get('failure_details') or {}).get('http_status'),
                        'error_type':row.get('error_type'),'provider_stop_reason':row.get('provider_stop_reason'),
                        'shared_tokens_remaining':limit-sum(r['charged'] for r in snapshot.values())},ensure_ascii=False),flush=True)
            wave.update(status='finished' if not fatal else 'interrupted',finished_at=common.utc_now())
            wave['seconds']=(datetime.fromisoformat(wave['finished_at'])-datetime.fromisoformat(wave['started_at'])).total_seconds()
            save('running');todo=todo[len(admitted):]
            if fatal:save('storage_or_worker_error');return 2
            provider_reason=next((r.get('provider_stop_reason') for r in summary['rows'] if r['wave']==number and r.get('provider_stop_reason')),None)
            if provider_reason:save(provider_reason);return 2
            if len(summary['rows'])>=manifest['count']:save('completed');return 0
            # Settlement may free space after a smaller admitted wave; recheck
            # before the next one rather than stopping on the old reservation.
        if case_cap_truncated:save('case_limit_reached');return 0
        save('completed' if len(summary['rows'])==manifest['count'] else 'input_exhausted');return 0 if summary['status']=='completed' else 2


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--output-dir',default='data/runs/request-probe-1000-v002')
    parser.add_argument('--wave-size',type=int,default=5,choices=range(1,21))
    parser.add_argument('--scheduling',choices=('waves','rolling'),default='waves')
    parser.add_argument('--delay-seconds',type=float,default=2)
    parser.add_argument('--timeout',type=float,default=300)
    parser.add_argument('--max-accounted-tokens',type=int,default=3500000)
    parser.add_argument('--stop-new-at',default='2026-11-30T05:10:00+07:00',help='Offset-aware cutoff; empty string disables')
    mode=parser.add_mutually_exclusive_group();mode.add_argument('--run',action='store_true');mode.add_argument('--status',action='store_true')
    args=parser.parse_args()
    if not math.isfinite(args.delay_seconds) or args.delay_seconds<0 or not math.isfinite(args.timeout) or args.timeout<=0 or args.max_accounted_tokens<=0:parser.error('Invalid delay/timeout/budget')
    if args.stop_new_at:
        try:
            if datetime.fromisoformat(args.stop_new_at).utcoffset() is None:raise ValueError()
        except ValueError:parser.error('--stop-new-at must have timezone offset')
    try:return execute(args)
    except BlockingIOError:print('Runner khác đang giữ lock; không gửi request.',file=sys.stderr);return 2
    except Exception as exc:print('Stopped: '+type(exc).__name__+'; inspect local artifacts. No automatic retry.',file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
