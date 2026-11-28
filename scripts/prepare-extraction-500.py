"""Prepare 500 source-pinned inputs offline; never calls a model."""
import argparse
from collections import Counter,defaultdict
import hashlib
import heapq
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.task7_inputs import CompactRelease,file_sha
from vnlegal.extraction_batch import narrative_region,narrative_segments
from vnlegal.context_experiment import extraction_schema
from vnlegal.format_experiment import material


def dump(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--workspace',type=Path,required=True)
    a=p.parse_args();workspace=a.workspace.resolve();release=CompactRelease(workspace)
    out=workspace/'data/runs/kb-extraction-500-v001';out.mkdir(parents=True,exist_ok=False)
    pools=defaultdict(list);counts=Counter();seed='kb-extraction-500-v001'
    for name in sorted(release.manifest['files']):
        if not name.startswith('cases/') or not name.endswith('/cases.json'):continue
        shard=name.split('/')[1]
        for row in release.rows(name):
            counts['corpus_records']+=1;facts=row.get('facts')
            if not facts:counts['missing_facts']+=1;continue
            if not 400<=len(facts)<=18000:counts['outside_raw_length_bound']+=1;continue
            band='short' if len(facts)<=2500 else 'medium' if len(facts)<=6000 else 'long'
            stratum=shard+':'+band;rank=int(hashlib.sha256((seed+':'+row['case_id']).encode()).hexdigest(),16)
            item=(-rank,row['case_id'],facts);heap=pools[stratum]
            if len(heap)<300:heapq.heappush(heap,item)
            elif item>heap[0]:heapq.heapreplace(heap,item)
        print(json.dumps({'shard':shard,'scanned':counts['corpus_records']}),flush=True)
    candidates={item[1] for heap in pools.values() for item in heap}
    by_case={};source_map={};reference_map={}
    for shard in sorted({key.split(':')[0] for key in pools}):
        prefix='cases/'+shard
        for ref in release.rows(prefix+'/references.json'):
            if ref['subject_id'] in candidates and ref['field']=='facts':
                if ref['subject_id'] in reference_map:raise ValueError('Ambiguous facts reference')
                reference_map[ref['subject_id']]=ref
        source_ids={r['source_id'] for r in reference_map.values()}
        for s in release.rows(prefix+'/sources.json'):
            if s['source_id'] in source_ids:source_map[s['source_id']]=s
    rules=(ROOT/'prompts/features-context-ab.md').read_text().replace(
        'Chỉ trả JSON theo output_schema, không thêm verified/gold/split.',
        'Theo output_contract và output_format được cấp, không thêm verified/gold/split.')
    rules+='\nGiữ tối đa 3 evidence_ids mỗi item; nếu cần nhiều hơn hãy tách item. '+\
           'Không dùng người bị thu giữ làm người thực hiện hành động thu giữ. '+\
           'Không lặp đặc trưng giữa các nhóm. Giữ nguyên cả lỗi OCR ở trường as_written. '+\
           'Không biến toàn bộ khối lượng thu giữ thành khối lượng đã xét nghiệm khi chỉ xét nghiệm mẫu.'
    queues={key:iter(sorted(heap,key=lambda x:-x[0])) for key,heap in pools.items()}
    selected=[];excluded=[];seen_text=set();active=sorted(queues);round_number=0
    while len(selected)<500 and active:
        round_number+=1
        for key in list(active):
            if len(selected)>=500:break
            accepted=False
            while not accepted:
                try:_,cid,facts=next(queues[key])
                except StopIteration:active.remove(key);break
                try:
                    ref=reference_map[cid]
                    if ref['order']!=0 or ref['role']!='source_text':raise ValueError('Invalid facts reference role')
                    src=source_map[ref['source_id']];path=release.path(src['uri'])
                    if file_sha(path)!=src['sha256']:raise ValueError('Source hash mismatch')
                    text=path.read_text();passage={'case_id':cid,'source_start':ref['char_start'],
                        'source_end':ref['char_end'],'text':facts}
                    region,dropped=narrative_region(passage,text)
                    if len(region['text'])>7000 or len(region['text'].encode())>22000:raise ValueError('Narrative outside bounded scope')
                    fingerprint=hashlib.sha256(' '.join(region['text'].casefold().split()).encode()).hexdigest()
                    if fingerprint in seen_text:raise ValueError('Duplicate normalized narrative')
                    bundle=narrative_segments(region,text)
                    if not 2<=len(bundle['segments'])<=50:raise ValueError('Segment count outside bound')
                    content=material(cid,bundle['segments'],rules,'text','json')
                    if len(content.encode())>50000:raise ValueError('Prompt outside byte budget')
                except (ValueError,KeyError) as exc:
                    excluded.append({'case_id':cid,'status':'input_blocked','reason':str(exc)});continue
                folder=out/'inputs'/cid.replace(':','-');folder.mkdir(parents=True)
                dump(folder/'source-map.json',{'case_id':cid,'source':src,'passage':region,'bundle':bundle,
                     'source_reference':ref,'leakage_freedom_verified':False})
                for filename,rows in [('segments.jsonl',bundle['segments']),('excluded-segments.jsonl',[
                        {**r,'text':text[r['start']:r['end']]} for r in dropped])]:
                    (folder/filename).write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows))
                request={'role':'kb_extraction_500_v001','content':content,'output_format':'json'}
                dump(folder/'request.json',request);dump(folder/'output.schema.json',extraction_schema(cid))
                (folder/'prompt.txt').write_text(content)
                entry={'case_id':cid,'stratum':key,'batch':len(selected)//5+1,'source':src,
                    'request':str((folder/'request.json').relative_to(workspace)),
                    'request_sha256':file_sha(folder/'request.json'),'source_map_sha256':file_sha(folder/'source-map.json'),
                    'narrative_characters':len(region['text']),'segments':len(bundle['segments']),
                    'input_bytes':len(content.encode()),'status':'ready','narrative_sha256':fingerprint}
                selected.append(entry);seen_text.add(fingerprint);accepted=True
                if len(selected)==500:break
    (out/'selection.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in selected))
    (out/'input-blocked.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in excluded))
    if len(selected)!=500:raise ValueError('Not enough eligible distinct inputs')
    batches=out/'batches';batches.mkdir()
    for i in range(100):dump(batches/f'batch-{i+1:03d}.json',{'batch':i+1,'case_ids':[r['case_id'] for r in selected[5*i:5*i+5]],'status':'prepared'})
    dump(out/'manifest.json',{'status':'prepared_offline','count':500,'batches':100,'api_calls':0,
        'counts':dict(counts),'blocked_candidates':len(excluded),'selected_strata':dict(Counter(r['stratum'] for r in selected)),
        'selection':'lowest salted SHA256 candidate pool (300 per shard/raw-facts-length stratum), deterministic round-robin eligible sources',
        'seed':seed,'length_bounds':'raw facts 400..18000 chars; retained narrative 300..7000 chars, <=22000 UTF8 bytes; 2..50 segments',
        'limitations':'bounded construction sample, not representative or benchmark; no trusted offence taxonomy supplied; exact normalized narrative dedup only',
        'release_manifest_sha256':file_sha(release.base/'release-manifest.json'),
        'selection_sha256':file_sha(out/'selection.jsonl'),'code_sha256':file_sha(Path(__file__)),
        'ledger':'data/runs/kb-autonomous-v001/token-ledger.sqlite3','max_requests':500,
        'model':'gpt-6.1-sol','retry_authorized':False,'semantic_verified':False})
    dump(out/'checkpoint.json',{'status':'prepared','completed_case_ids':[],'post_attempts':0,'first_batch_audited':False})
    dump(out/'README.json',{'start_here':'manifest.json','inputs':'inputs/cbba-<id>/prompt.txt and segments.jsonl',
                           'outputs':'responses/cbba-<id>/','classification':'validation.json','progress':'summary.json'})
    print(json.dumps({'prepared':len(selected),'blocked_candidates':len(excluded),'api_called':False}))


if __name__=='__main__':main()
