"""Prepare an explicit case-ID scope offline; never guess a24000-case subset."""
import argparse
from collections import Counter
import fcntl
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.task7_inputs import CompactRelease,file_sha
from vnlegal.datasets import inside
from vnlegal.extraction_batch import narrative_region,narrative_segments
from vnlegal.context_experiment import extraction_schema
from vnlegal.format_experiment import material
spec=importlib.util.spec_from_file_location('remaining_common',ROOT/'scripts/run-request-probe-50.py')
common=importlib.util.module_from_spec(spec);spec.loader.exec_module(common)


def case_ids(path):
    """Accept JSON array, JSONL objects/strings or plain one-ID-per-line text."""
    text=path.read_text().strip()
    if not text:raise ValueError('Case list is empty')
    if text.startswith('['):records=json.loads(text)
    else:
        records=[]
        for line in text.splitlines():
            line=line.strip()
            if not line:continue
            records.append(json.loads(line) if line.startswith(('{','"')) else line)
    if not isinstance(records,list):raise ValueError('Case list must be a list')
    result=[]
    for item in records:
        identifier=item.get('case_id') if isinstance(item,dict) else item
        if not isinstance(identifier,str) or re.fullmatch(r'cbba:\d+',identifier) is None:
            raise ValueError('Expected cbba:<digits> case IDs')
        result.append(identifier)
    if not result or len(set(result))!=len(result):raise ValueError('Empty or duplicate case IDs')
    return result


def history(workspace,require_settled=True):
    """Keep all historical outcomes, including uncertain and failed requests."""
    seen=set();baseline=[]
    for path in sorted((workspace/'data/runs').glob('*/summary.json')):
        value=common.read(path);rows=value.get('rows',[])
        if not isinstance(rows,list):continue
        ids={r['case_id'] for r in rows if isinstance(r,dict) and 'case_id' in r}
        if not ids:continue
        if require_settled and any(r.get('status')=='requesting' for r in rows if isinstance(r,dict)):
            raise ValueError('A historical run has unresolved requesting rows; reconcile before preparation')
        seen.update(ids);baseline.append({'path':str(path.relative_to(workspace)),
            'sha256':file_sha(path),'cases':len(ids)})
    hashes={}
    selectors=list((workspace/'data/runs').glob('*/selection.jsonl'))+list((workspace/'data/runs').glob('*/input-cohort/selection.jsonl'))
    for path in selectors:
        for line in path.read_text().splitlines():
            row=json.loads(line)
            if row['case_id'] in seen and row.get('narrative_sha256'):
                hashes[row['narrative_sha256']]=row['case_id']
    return seen,baseline,hashes


def prepare(args,release_factory=CompactRelease):
    workspace=args.workspace.resolve();ids_path=inside(workspace,args.case_list)
    requested=case_ids(ids_path);requested_set=set(requested)
    run_dir=inside(workspace,args.output_dir);out=run_dir/'input-cohort'
    if out.exists() or (run_dir/'summary.json').exists():
        raise FileExistsError('Prepared cohort or existing run found; do not overwrite')
    lock=(workspace/'data/runs/kb-extraction-500-v001/runner.lock').open('r')
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        seen,baseline,narratives=history(workspace)
        covered=requested_set & seen;pending=requested_set-seen
        source_manifest=common.read(workspace/'data/runs/kb-extraction-500-v001/manifest.json')
        ledger_path=inside(workspace,source_manifest['ledger'])
        _,ledger_rows=common.ledger_snapshot(ledger_path)
        release=release_factory(workspace)
        rules=(ROOT/'prompts/features-context-ab.md').read_text().replace(
            'Chỉ trả JSON theo output_schema, không thêm verified/gold/split.',
            'Theo output_contract và output_format được cấp, không thêm verified/gold/split.')
        rules+='\nGiữ tối đa 3 evidence_ids mỗi item; nếu cần nhiều hơn hãy tách item. '+\
            'Không dùng người bị thu giữ làm người thực hiện hành động thu giữ. '+\
            'Không lặp đặc trưng giữa các nhóm. Giữ nguyên cả lỗi OCR ở trường as_written. '+\
            'Không biến toàn bộ khối lượng thu giữ thành khối lượng đã xét nghiệm khi chỉ xét nghiệm mẫu.'
        out.mkdir(parents=True,exist_ok=False)
        selection_path=out/'selection.jsonl';blocked_path=out/'input-blocked.jsonl'
        counts=Counter();encountered=set();selected_count=0;blocked_count=0
        with selection_path.open('x') as selected_file,blocked_path.open('x') as blocked_file:
            def block(cid,reason,duplicate_of=None):
                nonlocal blocked_count
                row={'case_id':cid,'status':'input_blocked','reason':reason}
                if duplicate_of:row['duplicate_of']=duplicate_of
                blocked_file.write(json.dumps(row,ensure_ascii=False)+'\n');blocked_count+=1;counts[reason]+=1
            for name in sorted(release.manifest['files']):
                if not name.startswith('cases/') or not name.endswith('/cases.json'):continue
                shard=name.split('/')[1];candidates={}
                for row in release.rows(name):
                    cid=row['case_id']
                    if cid not in pending:continue
                    if cid in encountered:raise ValueError('Duplicate source case ID')
                    encountered.add(cid);facts=row.get('facts')
                    if not isinstance(facts,str) or not 400<=len(facts)<=18000:
                        block(cid,'raw_facts_missing_or_outside_bound');continue
                    candidates[cid]=facts
                if not candidates:continue
                refs={}
                for ref in release.rows('cases/'+shard+'/references.json'):
                    if ref['subject_id'] in candidates and ref['field']=='facts':
                        if ref['subject_id'] in refs:raise ValueError('Ambiguous source reference')
                        refs[ref['subject_id']]=ref
                source_ids={r['source_id'] for r in refs.values()}
                sources={s['source_id']:s for s in release.rows('cases/'+shard+'/sources.json') if s['source_id'] in source_ids}
                for cid,facts in candidates.items():
                    try:
                        ref=refs[cid]
                        if ref['order']!=0 or ref['role']!='source_text':raise ValueError('source_reference_invalid')
                        src=sources[ref['source_id']];path=release.path(src['uri'])
                        if file_sha(path)!=src['sha256']:raise ValueError('source_hash_changed')
                        text=path.read_text();passage={'case_id':cid,'source_start':ref['char_start'],'source_end':ref['char_end'],'text':facts}
                        region,dropped=narrative_region(passage,text)
                        if len(region['text'])>7000 or len(region['text'].encode())>22000:raise ValueError('narrative_outside_bound')
                        narrative_hash=hashlib.sha256(' '.join(region['text'].casefold().split()).encode()).hexdigest()
                        if narrative_hash in narratives:
                            block(cid,'duplicate_normalized_narrative',narratives[narrative_hash]);continue
                        bundle=narrative_segments(region,text)
                        if not 2<=len(bundle['segments'])<=50:raise ValueError('segment_count_outside_bound')
                        content=material(cid,bundle['segments'],rules,'text','json')
                        if len(content.encode())>50000:raise ValueError('prompt_outside_byte_budget')
                        request={'role':'kb_extraction_500_v001','content':content,'output_format':'json'}
                        request_id,_,_=common.fingerprint(source_manifest['model'],request)
                        if request_id in ledger_rows:
                            block(cid,'request_already_in_shared_ledger');continue
                    except (ValueError,KeyError,OSError) as exc:
                        # Retain known rule names without echoing arbitrary data.
                        known={'source_reference_invalid','source_hash_changed','narrative_outside_bound',
                            'segment_count_outside_bound','prompt_outside_byte_budget',
                            'No sufficiently clear narrative region','Document header without clear narrative heading',
                            'Oversized sentence requires separate segmentation','Stale facts source','Stale narrative'}
                        reason=str(exc)
                        block(cid,reason if reason in known else 'input_validation_'+type(exc).__name__);continue
                    folder=out/'inputs'/cid.replace(':','-');folder.mkdir(parents=True,exist_ok=False)
                    common.dump(folder/'source-map.json',{'case_id':cid,'source':src,'passage':region,
                        'bundle':bundle,'source_reference':ref,'leakage_freedom_verified':False})
                    for filename,items in [('segments.jsonl',bundle['segments']),('excluded-segments.jsonl',[
                            {**r,'text':text[r['start']:r['end']]} for r in dropped])]:
                        (folder/filename).write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in items))
                    common.dump(folder/'request.json',request);common.dump(folder/'output.schema.json',extraction_schema(cid));(folder/'prompt.txt').write_text(content)
                    band='short' if len(facts)<=2500 else 'medium' if len(facts)<=6000 else 'long'
                    entry={'case_id':cid,'stratum':shard+':'+band,'batch':selected_count//5+1,'source':src,
                        'request':str((folder/'request.json').relative_to(workspace)),
                        'request_sha256':file_sha(folder/'request.json'),'source_map_sha256':file_sha(folder/'source-map.json'),
                        'narrative_characters':len(region['text']),'segments':len(bundle['segments']),
                        'input_bytes':len(content.encode()),'status':'ready','narrative_sha256':narrative_hash}
                    selected_file.write(json.dumps(entry,ensure_ascii=False)+'\n');selected_count+=1;narratives[narrative_hash]=cid
                print(json.dumps({'shard':shard,'ready_remaining':selected_count,'blocked_remaining':blocked_count},ensure_ascii=False),flush=True)
            for cid in sorted(pending-encountered):block(cid,'case_id_not_found_in_pinned_release')
        assert len(covered)+selected_count+blocked_count==len(requested)
        (out/'requested-case-ids.txt').write_text('\n'.join(requested)+'\n')
        common.dump(out/'manifest.json',{'status':'prepared_offline','count':selected_count,
            'cumulative_target':len(covered)+selected_count,'baseline_unique_cases':len(covered),
            'baseline_case_ids':sorted(covered),'baseline':baseline,'model':source_manifest['model'],
            'ledger':source_manifest['ledger'],'selection_sha256':file_sha(selection_path),
            'scope':{'requested_cases':len(requested),'previously_attempted_in_requested_scope':len(covered),
                'new_ready_cases':selected_count,'blocked_cases_pending_later_work':blocked_count,
                'source_case_list':str(ids_path.relative_to(workspace)),'source_case_list_sha256':file_sha(ids_path),
                'pinned_case_list_sha256':file_sha(out/'requested-case-ids.txt'),
                'completion_note':'Worker completed means all READY cases attempted; blocked cases still need later work.'},
            'blocked_reasons':dict(counts),'input_blocked_sha256':file_sha(blocked_path),
            'release_manifest_sha256':file_sha(release.base/'release-manifest.json'),
            'preparation_code_sha256':file_sha(Path(__file__)), 'api_called':False,
            'limits':'Same prior engineering bounds: raw400..18000chars,narrative<=7000chars/22000UTF8bytes,2..50segments,prompt<=50000bytes. Never silently truncate to fit.'})
        result=common.read(out/'manifest.json')
        print(json.dumps({'api_called':False,'scope':result['scope'],'ready_target_including_previous':result['cumulative_target'],'output_directory':str(out)},ensure_ascii=False,indent=2))
        return result
    finally:lock.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--case-list',required=True,help='Repository-local text/JSON/JSONL list of exact case IDs')
    parser.add_argument('--output-dir',default='data/runs/request-remaining-v001');args=parser.parse_args()
    try:prepare(args);return 0
    except BlockingIOError:print('Runner khác đang hoạt động; chưa chuẩn bị input.',file=sys.stderr);return 2
    except Exception as exc:print('Preparation stopped: '+type(exc).__name__+'; no model API called.',file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
