"""Run one sequential Codex worker from approved checkpoints; no system service changes."""
import argparse
from datetime import datetime, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time

CODE = Path(__file__).resolve().parents[1]
DEFAULT_SESSION = '01a20155-0dbf-7553-b925-552623fa54a0'


def next_reset(now=None):
    from zoneinfo import ZoneInfo
    now = now or datetime.now(ZoneInfo('Asia/Ho_Chi_Minh'))
    wake = now.replace(hour=23, minute=13, second=0, microsecond=0)
    if wake <= now:
        wake += timedelta(days=1)
    return wake


def quota_error(text):
    return bool(re.search(r'usage_limit_reached|usage limit|insufficient_quota|quota exceeded|hit your.*limit',text,re.I))


def quota_retry_epoch(now=None):
    from zoneinfo import ZoneInfo
    now=now or datetime.now(ZoneInfo('Asia/Ho_Chi_Minh'))
    tonight=now.replace(hour=23,minute=13,second=0,microsecond=0)
    return tonight.timestamp() if now<tonight else now.timestamp()+1800


def store(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    temporary.replace(path)


def command(session, schema, output):
    # Normal workspace sandbox + automatic approval review. Never bypass protections.
    workspace=output.parents[3]
    return ['codex','--approve-for-me','-C',str(CODE),'--add-dir',str(workspace),
            'exec','--sandbox','workspace-write','--json',
            '--output-schema',str(schema),'-o',str(output),'-']


def completion_evidence(workspace, value):
    """Do not stop solely because the model wrote status=complete."""
    path=(workspace/'data/runs/kb-autonomous-v001/completion-audit.json').resolve()
    if not path.is_file():return False
    audit=json.loads(path.read_text())
    required={'scope','fact','ontology','rule','agents','tests','budget','review','publication'}
    if audit.get('status')!='passed' or set(audit.get('requirements',{}))!=required:return False
    for row in audit['requirements'].values():
        if row.get('status')!='passed' or not row.get('evidence'):return False
        for evidence in row['evidence']:
            target=(workspace/evidence['path']).resolve()
            if not target.is_relative_to(workspace) or not target.is_file():return False
            h=hashlib.sha256()
            with target.open('rb') as stream:
                for block in iter(lambda:stream.read(1048576),b''):h.update(block)
            if h.hexdigest()!=evidence['sha256']:return False
    return audit.get('benchmarks_run') is False and audit.get('main_merged') is False


def supervise(workspace, run, session, scheduled):
    stop=run/'STOP'
    deadline=datetime.fromisoformat('2026-11-28T05:00:00+07:00').timestamp()
    with (run/'supervisor.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('A supervisor is already running')
        def status(state,**extra):
            store(run/'supervisor.json',{'status':state,'pid':os.getpid(),
                'updated_at':datetime.now().astimezone().isoformat(),**extra})
        def wait_until(epoch):
            while time.time()<epoch:
                if stop.exists() or time.time()>=deadline:status('stopped',reason='stop_or_deadline');return False
                time.sleep(min(2,max(0,epoch-time.time())))
            return not stop.exists() and time.time()<deadline
        if scheduled:
            wake=next_reset()
            status('scheduled',wake_at=wake.isoformat(),session_id=session)
            if not wait_until(wake.timestamp()):return
        if not wait_until(time.time()+30):return
        no_progress=0
        previous_artifacts={}
        for turn in range(100):
            if stop.exists() or time.time()>=deadline:status('stopped',reason='stop_or_deadline');return
            stamp=str(time.time_ns())
            output=run/(stamp+'-result.json');log=run/(stamp+'-events.jsonl')
            schema=CODE/'config/kb-autonomous-result.schema.json'
            prompt=(CODE/'prompts/kb-autonomous.md').read_text()
            prompt+='\nWorkspace dữ liệu hiện tại: '+str(workspace)+'\nCode root: '+str(CODE)+'\nĐây là worker tuần tự riêng; không resume hội thoại TUI đang mở. Đọc checkpoint trước, không tạo worker con.\n'
            status('running',turn=turn,session_id=session,log=log.name)
            before_head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=CODE,text=True).strip()
            with log.open('x') as stream:
                process=subprocess.Popen(command(session,schema,output),stdin=subprocess.PIPE,
                    stdout=stream,stderr=subprocess.STDOUT,text=True,cwd=CODE,start_new_session=True)
                process.stdin.write(prompt);process.stdin.close()
                while process.poll() is None:
                    if stop.exists() or time.time()>=deadline:
                        os.killpg(process.pid,signal.SIGTERM)
                        try:process.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            os.killpg(process.pid,signal.SIGKILL);process.wait()
                        status('stopped',turn=turn);return
                    time.sleep(2)
            if process.returncode:
                with log.open('rb') as stream:
                    stream.seek(max(0,log.stat().st_size-65536))
                    tail=stream.read().decode(errors='replace')
                if quota_error(tail):
                    # First advertised reset, then conservative retries; never bypass quota.
                    reset_file=run/'initial-reset-consumed'
                    wake=quota_retry_epoch() if not reset_file.exists() else time.time()+1800
                    reset_file.touch(exist_ok=True)
                    status('waiting_codex_reset',retry_at=datetime.fromtimestamp(wake).astimezone().isoformat())
                    if not wait_until(wake):return
                    continue
                # Same session may still be active in the foreground. Do not fork another.
                if re.search(r'already.*(?:running|active)|thread.*busy|turn.*in progress',tail,re.I):
                    status('waiting_session_idle')
                    if not wait_until(time.time()+60):return
                    continue
                status('blocked_external',reason='Codex CLI failed; inspect local event log',exit_code=process.returncode)
                return
            if not output.exists():status('blocked_external',reason='Missing structured result');return
            result=json.loads(output.read_text())
            if result.get('status')=='complete':
                if completion_evidence(workspace,result):status('complete',result=output.name);return
                status('blocked_external',reason='Completion evidence is missing or inconsistent');return
            if result.get('status')=='blocked':status('blocked_external',result=output.name);return
            after_head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=CODE,text=True).strip()
            artifacts={}
            for name in result.get('progress_artifacts',[]):
                for base in (CODE,workspace):
                    target=(base/name).resolve()
                    if target.is_relative_to(workspace) and target.is_file():
                        # Hash actual artifacts, not just the worker's progress assertion.
                        h=hashlib.sha256()
                        with target.open('rb') as stream:
                            for block in iter(lambda:stream.read(1048576),b''):h.update(block)
                        artifacts[str(target)]=h.hexdigest()
                        break
            changed=before_head!=after_head or any(previous_artifacts.get(k)!=v for k,v in artifacts.items())
            no_progress=0 if changed else no_progress+1
            previous_artifacts.update(artifacts)
            if no_progress>=3:status('blocked_external',reason='Three turns without recorded artifacts');return
        status('stopped_safety_limit',reason='100 turns; inspect before extending')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['check','start','schedule','status','stop','clean'])
    p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--session-id',default=DEFAULT_SESSION)
    args=p.parse_args();workspace=args.workspace.resolve()
    run=workspace/'data/runs/kb-autonomous-v001';run.mkdir(parents=True,exist_ok=True)
    if args.action=='check':
        print(json.dumps({'codex_available':bool(shutil.which('codex')),
            'code_root':str(CODE),'workspace':str(workspace),
            'scheduled_at':next_reset().isoformat(),'network_called':False},ensure_ascii=False));return
    if args.action=='status':
        state=json.loads((run/'supervisor.json').read_text()) if (run/'supervisor.json').exists() else {'status':'not_started'}
        # PID existence alone is not proof of process identity; report lock ownership too.
        with (run/'supervisor.lock').open('a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);state['supervisor_lock_held']=False
            except BlockingIOError:state['supervisor_lock_held']=True
        print(json.dumps(state,ensure_ascii=False,indent=2));return
    if args.action=='stop':
        (run/'STOP').touch();print('Đã yêu cầu dừng; không xóa dữ liệu hoặc credentials.');return
    if args.action=='clean':
        # Undo only our stop/state markers, after proving no supervisor owns its lock.
        with (run/'supervisor.lock').open('a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise RuntimeError('Stop the supervisor and wait before clean')
            for name in ('STOP','supervisor.json','supervisor.tmp','initial-reset-consumed'):
                (run/name).unlink(missing_ok=True)
        print('Đã dọn marker; giữ ledger, output, log, code và credentials.');return
    if (run/'STOP').exists():raise RuntimeError('STOP exists; inspect then clean before restarting')
    try:supervise(workspace,run,args.session_id,args.action=='schedule')
    except Exception as exc:
        store(run/'supervisor-error.json',{'error_type':type(exc).__name__})
        raise SystemExit(2) from None


if __name__=='__main__':main()
