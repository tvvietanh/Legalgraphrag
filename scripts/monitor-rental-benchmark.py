"""SSH-only result backup. This controller never imports or runs an inference model."""
import argparse
from datetime import datetime, timezone
import getpass
import hashlib
import json
import os
from pathlib import Path
import shlex
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'data/tools/ssh-client'))


def checksum(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()


def synchronize(client, remote, local):
    import io
    import tarfile
    local.mkdir(parents=True,exist_ok=True)
    cached=local/'sync-receipt.json'
    previous=json.loads(cached.read_text(encoding='utf-8')).get('entries',[]) if cached.exists() else []
    known={e['path']:e['sha256'] for e in previous if (local/e['path']).exists() and checksum(local/e['path'])==e['sha256']}
    code="""import pathlib,json,hashlib,sys,tarfile,io,time
r=pathlib.Path(REMOTE)
known=json.loads(sys.stdin.readline());entries=[]
with tarfile.open(fileobj=sys.stdout.buffer,mode='w|gz',compresslevel=1) as tar:
 for p in sorted(r.rglob('*')):
  if not p.is_file() or p.suffix not in ('.json','.jsonl','.csv','.md','.svg','.png','.mmd','.txt') or 'query-embedding-cache' in p.parts or p.name=='sync-heartbeat.json':continue
  data=p.read_bytes();name=p.relative_to(r).as_posix();sha=hashlib.sha256(data).hexdigest()
  entries.append(dict(path=name,bytes=len(data),sha256=sha))
  if known.get(name)==sha:continue
  item=tarfile.TarInfo(name);item.size=len(data);item.mtime=int(time.time());tar.addfile(item,io.BytesIO(data))
 data=json.dumps(entries).encode();item=tarfile.TarInfo('__sync_manifest__.json');item.size=len(data);tar.addfile(item,io.BytesIO(data))
""".replace('REMOTE',repr(remote))
    stdin,stdout,stderr=client.exec_command('python3 -c '+shlex.quote(code),timeout=300)
    stdin.write(json.dumps(known)+'\n');stdin.flush();stdin.channel.shutdown_write()
    staging=local/'sync-staging'/uuid.uuid4().hex;staging.mkdir(parents=True)
    entries=None;received=[]
    with tarfile.open(fileobj=stdout,mode='r|gz') as tar:
        for member in tar:
            if not member.isfile():raise ValueError('Unexpected backup member')
            stream=tar.extractfile(member)
            if member.name=='__sync_manifest__.json':entries=json.load(stream);continue
            rel=Path(member.name)
            if rel.is_absolute() or '..' in rel.parts:raise ValueError('Unsafe backup path')
            dst=staging/rel;dst.parent.mkdir(parents=True,exist_ok=True)
            with dst.open('xb') as f:
                while True:
                    block=stream.read(1048576)
                    if not block:break
                    f.write(block)
            received.append(rel)
    error=stderr.read().decode()
    if stdout.channel.recv_exit_status() or entries is None:raise RuntimeError('Incomplete backup stream: '+error)
    manifest={e['path']:e for e in entries}
    for entry in entries:
        rel=Path(entry['path'])
        if rel.is_absolute() or '..' in rel.parts:raise ValueError('Unsafe manifest path')
        candidate=staging/rel if (staging/rel).exists() else local/rel
        if not candidate.exists() or candidate.stat().st_size!=entry['bytes'] or checksum(candidate)!=entry['sha256']:
            raise ValueError('Backup hash mismatch; staging retained')
    for rel in received:
        target=local/rel;target.parent.mkdir(parents=True,exist_ok=True)
        if rel.as_posix() not in manifest:raise ValueError('Unlisted backup member')
        if target.exists():
            mutable=target.name in ('driver-state.json','report.json','per-query.csv','README.md','timing.json','blinded-human-review.jsonl','human-review-key.json') or target.suffix in ('.svg','.png')
            if not mutable:raise ValueError('Immutable result changed: '+str(rel))
            backup=local/'backup-history'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')/rel
            backup.parent.mkdir(parents=True,exist_ok=True);os.replace(target,backup)
        os.replace(staging/rel,target)
    receipt=dict(synced_at=datetime.now(timezone.utc).isoformat(),files=len(entries),copied=len(received),entries=entries)
    tmp=cached.with_suffix('.json.partial');tmp.write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8');os.replace(tmp,cached)
    # Acknowledge only after a complete, hash-verified delta archive has landed.
    ack="import pathlib,os,json; p=pathlib.Path("+repr(remote+'/sync-heartbeat.json')+"); p.parent.mkdir(parents=True,exist_ok=True); t=p.with_suffix('.json.partial'); t.write_text("+repr(json.dumps({'synced_at':receipt['synced_at'],'files':len(entries)}))+"); os.replace(t,p)"
    _,out,err=client.exec_command('python3 -c '+shlex.quote(ack),timeout=30)
    if out.channel.recv_exit_status():raise RuntimeError(err.read().decode())
    return {k:v for k,v in receipt.items() if k!='entries'}


def main():
    import paramiko
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host',required=True);p.add_argument('--port',type=int,required=True)
    p.add_argument('--user',default='root');p.add_argument('--remote-root',required=True)
    p.add_argument('--run',default='data/runs/labor-a-gpu-300-v001')
    p.add_argument('--deadline-utc');p.add_argument('--once',action='store_true')
    a=p.parse_args();rel=Path(a.run)
    if rel.is_absolute() or '..' in rel.parts or not rel.as_posix().startswith('data/runs/'):
        p.error('Run must be a relative data/runs path')
    if not a.once and not a.deadline_utc:p.error('Actual deadline required for monitor loop')
    password=os.environ.pop('LEGALGRAPHRAG_SSH_PASSWORD',None) or getpass.getpass('SSH password: ')
    end=datetime.fromisoformat(a.deadline_utc.replace('Z','+00:00')).timestamp() if a.deadline_utc else None
    failures=0
    while True:
        client=paramiko.SSHClient();client.load_host_keys(str(Path.home()/'.ssh/known_hosts'))
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        try:
            client.connect(a.host,port=a.port,username=a.user,password=password,look_for_keys=False,allow_agent=False,timeout=20)
            client.get_transport().set_keepalive(30)
            receipt=synchronize(client,a.remote_root.rstrip('/')+'/'+rel.as_posix(),ROOT/rel)
            failures=0;print(json.dumps(dict(event='sync_ok',**receipt)),flush=True)
        except Exception as exc:
            failures+=1;print(json.dumps(dict(event='sync_error',consecutive_failures=failures,error_type=type(exc).__name__,message=str(exc))),flush=True)
            if a.once:raise
        finally:client.close()
        if a.once or (end is not None and time.time()>=end):break
        # The worker refuses new calls after ten minutes without a successful heartbeat.
        time.sleep(min(300,max(1,end-time.time())))


if __name__=='__main__':main()
