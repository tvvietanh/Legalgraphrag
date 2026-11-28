"""Tighten unsubmitted source boundaries; preserve originals and the fixed cohort."""
import argparse
from collections import Counter
import json
import hashlib
from pathlib import Path
import shutil
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.datasets import inside,sha256
from vnlegal.extraction_batch import narrative_region,narrative_segments
from vnlegal.format_experiment import material


def dump(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--workspace',type=Path,required=True)
    a=p.parse_args();workspace=a.workspace.resolve();root=workspace/'data/runs/kb-extraction-500-v001'
    archive=workspace/'data/archive/kb-extraction-500-input-refinement-01';archive.mkdir(exist_ok=False)
    # Never touch the first audit batch, including its not-yet-submitted cases.
    rows=[json.loads(l) for l in (root/'selection.jsonl').read_text().splitlines()]
    for name in ('selection.jsonl','manifest.json','offline-validation.json'):
        shutil.copy2(root/name,archive/name)
    changes=[];blocked=[]
    for entry in rows[5:]:
        cid=entry['case_id']
        if (root/'responses'/cid.replace(':','-')).exists():raise ValueError('Refusing to change attempted input')
        request_path=inside(workspace,entry['request']);folder=request_path.parent
        mapping=json.loads((folder/'source-map.json').read_text());source_path=inside(workspace,entry['source']['uri'])
        if sha256(source_path)!=entry['source']['sha256']:raise ValueError('Changed canonical source')
        source=source_path.read_text()
        try:
            region,dropped=narrative_region(mapping['passage'],source)
            if region==mapping['passage']:continue
            bundle=narrative_segments(region,source)
            if len(bundle['segments'])<2:raise ValueError('Too little context after tightened boundary')
        except ValueError as exc:
            entry['status']='input_blocked';entry['block_reason']=str(exc)
            blocked.append({'case_id':cid,'reason':str(exc)});continue
        old=archive/cid.replace(':','-');old.mkdir()
        for name in ('source-map.json','segments.jsonl','excluded-segments.jsonl','request.json','prompt.txt'):
            shutil.copy2(folder/name,old/name)
        mapping['passage']=region;mapping['bundle']=bundle
        dump(folder/'source-map.json',mapping)
        (folder/'segments.jsonl').write_text(''.join(json.dumps(s,ensure_ascii=False)+'\n' for s in bundle['segments']))
        with (folder/'excluded-segments.jsonl').open('a') as stream:
            for r in dropped:stream.write(json.dumps({**r,'text':source[r['start']:r['end']]},ensure_ascii=False)+'\n')
        request=json.loads(request_path.read_text());rules=request['content'].split('\nCASE\n',1)[0].removeprefix('TASK\n')
        request['content']=material(cid,bundle['segments'],rules,'text','json');dump(request_path,request)
        (folder/'prompt.txt').write_text(request['content'])
        entry.update(request_sha256=sha256(request_path),source_map_sha256=sha256(folder/'source-map.json'),
            narrative_characters=len(region['text']),segments=len(bundle['segments']),input_bytes=len(request['content'].encode()),
            narrative_sha256=hashlib.sha256(' '.join(region['text'].casefold().split()).encode()).hexdigest())
        changes.append({'case_id':cid,'excluded':dropped,'previous_inputs':str(old.relative_to(workspace))})
    seen={}
    for entry in rows:
        digest=entry['narrative_sha256']
        if digest in seen and entry['batch']>1:
            entry.update(status='input_blocked',block_reason='Duplicate narrative after refinement')
            blocked.append({'case_id':entry['case_id'],'reason':entry['block_reason']})
        seen[digest]=entry['case_id']
    (root/'selection.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows))
    manifest=json.loads((root/'manifest.json').read_text());manifest.update(selection_sha256=sha256(root/'selection.jsonl'),
        input_revision=2,refined_inputs=len(changes),blocked_after_refinement=len(blocked),preserved_initial_batch=5)
    dump(root/'manifest.json',manifest)
    dump(root/'input-refinement.json',{'status':'completed_offline','changes':changes,'blocked':blocked,
        'model_called':False,'initial_five_preserved':True,'case_ids_unchanged':True})
    report={'status':'passed','inputs':len(rows),'ready':sum(r['status']=='ready' for r in rows),
            'segments':0,'total_prompt_utf8_bytes':0,'model_called':False,'verified':False}
    for entry in rows:
        request_path=inside(workspace,entry['request']);folder=request_path.parent
        assert sha256(request_path)==entry['request_sha256']
        assert sha256(folder/'source-map.json')==entry['source_map_sha256']
        mapping=json.loads((folder/'source-map.json').read_text());text=inside(workspace,entry['source']['uri']).read_text()
        assert sha256(inside(workspace,entry['source']['uri']))==entry['source']['sha256']
        for seg in mapping['bundle']['segments']:assert text[seg['start']:seg['end']]==seg['text']
        report['segments']+=len(mapping['bundle']['segments']);report['total_prompt_utf8_bytes']+=entry['input_bytes']
    dump(root/'offline-validation.json',report)
    print(json.dumps({'refined':len(changes),'blocked':len(blocked),'validation':report}))


if __name__=='__main__':main()
