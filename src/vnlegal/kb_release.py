"""Private KB release packaging and checksum-pinned, non-overwriting restore."""
from pathlib import Path
import hashlib
import json
import re
import tarfile

from .handoff import configure_hf,safe_restore
from .pass_snapshot import freeze,audit
from .rag.storage import file_digest,inside,read_json,write_json,write_rows

REPO='legalgraphrag-teamm/vn-legalgraphrag-data'
PREFIX='releases/kb-handoff-20261201-v001'
TOKEN=re.compile(rb'(?<![A-Za-z0-9_-])(?:sk-[A-Za-z0-9_-]{20,}|hf_[A-Za-z0-9]{25,})')


def collect_passes(root):
    root=Path(root).resolve();found={}
    workspaces=[root]+[p for p in sorted((root/'data/distributed').glob('*/labor-*')) if p.is_dir()]
    for workspace in workspaces:
        for path in sorted((workspace/'data/runs').glob('*/summary.json')):
            if not(path.parent.name.startswith('request-') or path.parent.name=='kb-extraction-500-v001'):continue
            rows=read_json(path).get('rows',[])
            if not isinstance(rows,list):continue
            for row in rows:
                if not isinstance(row,dict) or row.get('status')!='technical_pass':continue
                cid=row['case_id'];artifact=row.get('artifact_dir')
                origin=dict(case_id=cid,request_id=row.get('request_id'),workspace='before-split' if workspace==root else workspace.name,
                    summary=str(path.relative_to(root)),artifact_dir=str(inside(workspace,artifact).relative_to(root)) if artifact else None,
                    status='technical_pass',response_received=row.get('response_received',False))
                found.setdefault(cid,dict(case_id=cid,records=[]))['records'].append(origin)
                if 'preferred_record' not in found[cid] or artifact:found[cid]['preferred_record']=origin
    return found


def freeze_new_passes(root,release,new_snapshot):
    root=Path(root).resolve();release=inside(root,release);release.mkdir(parents=True,exist_ok=True)
    base=root/'data/kb/labor-a-pass-snapshot-20261201-v001'
    baseline={json.loads(line)['case_id'] for line in (base/'cases.jsonl').read_text().splitlines()}
    all_pass=collect_passes(root);extra=[r for cid,r in sorted(all_pass.items()) if cid not in baseline]
    inv=release/'new-pass-inventory.jsonl'
    if inv.exists():
        if inv.read_text()!=''.join(json.dumps(r,ensure_ascii=False,allow_nan=False)+'\n' for r in extra):raise ValueError('New-pass selection changed')
    else:write_rows(inv,extra)
    snapshot=inside(root,new_snapshot)
    if not snapshot.exists():freeze(root,inv,snapshot)
    if not (snapshot/'audit/report.json').exists():audit(snapshot)
    report=dict(total_pass_cases=len(all_pass),base_snapshot_cases=len(baseline),new_pass_cases=len(extra),
        current_kb_cases=652,user_excluded_cases=['cbba:334160','cbba:70512'],
        remaining_for_kb=len(all_pass)-654,new_snapshot=str(snapshot.relative_to(root)))
    write_json(release/'case-counts.json',report)
    return report


def regular_files(root,paths):
    files={}
    for rel in paths:
        raw=Path(root)/rel
        if raw.is_symlink() or any(p.is_symlink() for p in raw.parents if p.is_relative_to(root)):
            raise ValueError("Symlink forbidden in release")
        p=inside(root,rel)
        if not p.exists():raise ValueError('Missing package input: '+str(rel))
        for f in (sorted(p.rglob('*')) if p.is_dir() else [p]):
            if f.is_symlink():raise ValueError('Symlink forbidden in release')
            if not f.is_file():continue
            name=f.relative_to(root).as_posix()
            if (any(x in f.relative_to(root).parts for x in ('.hf','.git','.venv','__pycache__'))
                    or 'credentials' in f.name or f.name.startswith('.env') or f.suffix in ('.tmp','.partial')):
                raise ValueError('Forbidden release input: '+name)
            files[name]=f
    return files


def package_archive(root,paths,destination):
    root=Path(root).resolve();destination=inside(root,destination)
    if destination.exists():raise FileExistsError('Never overwrite a release archive')
    files=regular_files(root,paths);inventory={}
    for name,path in files.items():
        h=hashlib.sha256();tail=b''
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(1024*1024),b''):
                if TOKEN.search(tail+block):raise ValueError('Potential credential in package input: '+name)
                tail=block[-160:];h.update(block)
        inventory[name]=dict(sha256=h.hexdigest(),bytes=path.stat().st_size)
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tarfile.open(destination,'x:gz',compresslevel=3,dereference=True) as archive:
        for name,path in files.items():
            before=path.stat();archive.add(path,arcname=name,recursive=False);after=path.stat()
            if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('Input changed during archive')
    inv=destination.with_suffix('').with_suffix('.files.json')
    write_json(inv,dict(files=inventory),exclusive=True)
    return dict(path=destination.name,bytes=destination.stat().st_size,sha256=file_digest(destination),
        inventory=inv.name,inventory_sha256=file_digest(inv),files=len(files),unpacked_bytes=sum(v['bytes'] for v in inventory.values()))


def verify_archive(archive_path,inventory):
    expected=inventory['files'];seen=set()
    with tarfile.open(archive_path,'r:gz') as archive:
        for member in archive:
            name=member.name
            if (not member.isfile() or name in seen or name not in expected or Path(name).is_absolute()
                    or '..' in Path(name).parts or '\\' in name):raise ValueError('Unsafe/unexpected archive entry')
            h=hashlib.sha256();size=0
            with archive.extractfile(member) as stream:
                for block in iter(lambda:stream.read(1024*1024),b''):h.update(block);size+=len(block)
            if size!=expected[name]['bytes'] or h.hexdigest()!=expected[name]['sha256']:raise ValueError('Archive member checksum mismatch')
            seen.add(name)
    if seen!=set(expected):raise ValueError('Missing archive member')
    return len(seen)



def verify_restored(destination,inventory):
    for name,expected in inventory['files'].items():
        path=inside(destination,name)
        if not path.is_file() or path.stat().st_size!=expected['bytes'] or file_digest(path)!=expected['sha256']:
            raise ValueError('Restored file checksum mismatch: '+name)
    return len(inventory['files'])


def restore(root,config,destination,*,download=False):
    root=Path(root).resolve();config=Path(config);release=read_json(config)
    destination=inside(root,destination)
    if not download:return dict(repo_id=release['repo_id'],revision=release['revision'],download=False)
    configure_hf(root)
    from huggingface_hub import hf_hub_download
    results={}
    for name,entry in release['artifacts'].items():
        archive=Path(hf_hub_download(release['repo_id'],entry['path'],revision=release['revision'],repo_type='dataset'))
        inv=Path(hf_hub_download(release['repo_id'],entry['inventory'],revision=release['revision'],repo_type='dataset'))
        if archive.stat().st_size!=entry['bytes'] or file_digest(archive)!=entry['sha256']:raise ValueError('Downloaded archive changed')
        if file_digest(inv)!=entry['inventory_sha256']:raise ValueError('Downloaded inventory changed')
        inventory=read_json(inv)
        count=verify_archive(archive,inventory);safe_restore(archive,destination)
        verify_restored(destination,inventory)
        results[name]=dict(files=count,sha256=entry['sha256'])
    return dict(repo_id=release['repo_id'],revision=release['revision'],destination=str(destination),results=results,
        extraction_started=False,paid_api_called=False)
