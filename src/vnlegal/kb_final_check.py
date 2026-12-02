"""Offline final checks and unapproved grouping/split proposals for a frozen KB input."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import blake2b, sha256
from io import BytesIO
from itertools import combinations
from pathlib import Path
import csv
import json
import random
import re
import unicodedata

from .agents.remote_model import strict_json
from .pass_snapshot import inside, read, rows, validate_case, write, write_rows
from .request_recovery import valid_usage


def assemble_for_audit(data):
    """Linear SSE assembly, with the same supported framing as the request parser."""
    if len(data) > 4 * 1024 * 1024:
        raise ValueError('Oversized response')
    events, content, model, usage, finish, done = [], [], None, None, None, False
    def event():
        nonlocal model, usage, finish, done
        if not events:return
        payload='\n'.join(events);events.clear()
        if payload=='[DONE]':done=True;return
        value=strict_json(payload)
        if not isinstance(value,dict) or 'error' in value:raise ValueError('Stream error')
        declared=value.get('model')
        if declared is not None:
            if not isinstance(declared,str) or (model is not None and model!=declared):raise ValueError('Model changed')
            model=declared
        current=value.get('usage')
        if current is not None:
            if usage is not None and usage!=current:raise ValueError('Usage changed')
            usage=current
        choices=value.get('choices',[])
        if not isinstance(choices,list) or len(choices)>1:raise ValueError('Unsupported choices')
        if choices:
            choice=choices[0]
            if not isinstance(choice,dict) or choice.get('index',0)!=0:raise ValueError('Invalid choice')
            delta=choice.get('delta',{})
            if not isinstance(delta,dict) or delta.get('tool_calls') or delta.get('function_call'):raise ValueError('Unsupported delta')
            text=delta.get('content')
            if text is not None:
                if not isinstance(text,str) or (finish is not None and text):raise ValueError('Invalid content')
                content.append(text)
            reason=choice.get('finish_reason')
            if reason is not None:
                if finish is not None and finish!=reason:raise ValueError('Finish changed')
                finish=reason
    for line in BytesIO(data):
        if len(line)>65536:raise ValueError('Oversized line')
        text=line.decode('utf-8').rstrip('\r\n')
        if not text:event()
        elif text.startswith('data:'):events.append(text[5:].removeprefix(' '))
        elif text.startswith(':') or text.startswith(('event:','id:','retry:')):continue
        else:raise ValueError('Unsupported framing')
        if done:break
    if events:event()
    if not done or model is None or finish is None:raise ValueError('Incomplete stream')
    return dict(model=model,usage=usage or {},choices=[dict(finish_reason=finish,message=dict(content=''.join(content)))])


def roundtrip(snapshot, case):
    refs=case['refs'];errors=[];attention=[]
    try:
        parsed=read(snapshot/refs['output']['path'])
        text=(snapshot/refs['raw_content']['path']).read_text(encoding='utf-8')
        if strict_json(text)!=parsed:errors.append('raw_content_output_mismatch')
        if 'raw_response' in refs:
            envelope=assemble_for_audit((snapshot/refs['raw_response']['path']).read_bytes())
        else:envelope=read(snapshot/refs['raw_response_json']['path'])
        choices=envelope['choices']
        if len(choices)!=1:raise ValueError('Unsupported envelope')
        if choices[0]['finish_reason']!='stop':errors.append('provider_incomplete_output')
        if strict_json(choices[0]['message']['content'])!=parsed:errors.append('wire_response_output_mismatch')
        usage=envelope.get('usage',{})
        if not valid_usage(usage):errors.append('invalid_wire_usage')
        reported=(case.get('original_row') or {}).get('usage',[])
        if not reported:attention.append('missing_recorded_usage')
        elif valid_usage(usage) and any(sum(u.get(k,0) for u in reported)!=usage[k]
                                      for k in ('prompt_tokens','completion_tokens','total_tokens')):
            errors.append('wire_recorded_usage_mismatch')
        metadata=read(snapshot/refs['metadata']['path'])
        if metadata.get('case_id')!=case['case_id']:errors.append('artifact_case_id_mismatch')
        if case['origin'].get('request_id') and metadata.get('request_id')!=case['origin']['request_id']:
            errors.append('artifact_request_id_mismatch')
        return dict(case_id=case['case_id'],errors=errors,attention=attention,model=envelope.get('model'))
    except (KeyError,ValueError,TypeError,IndexError,AttributeError,OSError) as exc:
        return dict(case_id=case['case_id'],errors=errors+['roundtrip_'+type(exc).__name__],attention=attention)


def normalize(text):
    return ' '.join(unicodedata.normalize('NFKC',text).casefold().split())


def proposed_groups(documents):
    """Only exact/whitespace-normalized full documents join provisional groups."""
    groups=defaultdict(list)
    for cid,text in documents.items():groups[sha256(normalize(text).encode()).hexdigest()].append(cid)
    return [dict(group_id='matter-proposal:'+key[:24],case_ids=sorted(ids),
                 evidence='exact_normalized_full_source' if len(ids)>1 else 'provisional_singleton',
                 reviewed=False) for key,ids in sorted(groups.items())]


def near_duplicates(narratives, threshold=.85, max_bucket=200):
    """Approximate MinHash candidates, exact 5-word-shingle Jaccard verification."""
    rng=random.Random(20261201);prime=4294967311
    permutations=[(rng.randrange(1,prime),rng.randrange(prime)) for _ in range(24)]
    shingles={};buckets=defaultdict(list)
    for cid,text in sorted(narratives.items()):
        words=re.findall(r'\w+',normalize(text))
        if len(words)<30:continue
        grams={' '.join(words[i:i+5]) for i in range(len(words)-4)}
        # Keep exact strings for the final Jaccard comparison; hashes select candidates only.
        shingles[cid]=grams
        hashes={int.from_bytes(blake2b(g.encode(),digest_size=8).digest(),'big')%prime for g in grams}
        signature=[min((a*x+b)%prime for x in hashes) for a,b in permutations]
        for band in range(6):buckets[(band,tuple(signature[band*4:band*4+4]))].append(cid)
    candidates=set();skipped=0
    for ids in buckets.values():
        if len(ids)>max_bucket:skipped+=1;continue
        candidates.update(combinations(ids,2))
    matches=[]
    for left,right in sorted(candidates):
        a,b=shingles[left],shingles[right]
        if min(len(a),len(b))/max(len(a),len(b))<threshold:continue
        score=len(a&b)/len(a|b)
        if score>=threshold:
            matches.append(dict(left_case_id=left,right_case_id=right,jaccard=score,
                                reviewed=False,automatically_merged=False))
    return matches,dict(method='24-permutation MinHash,6 bands x4; exact word5-shingle Jaccard',
                        threshold=threshold,documents_searched=len(shingles),candidate_pairs=len(candidates),
                        oversized_buckets_skipped=skipped,max_bucket=max_bucket,
                        exhaustive=False,limitation='May miss duplicate matters with different narratives, short texts or OCR noise.')


def finalize(snapshot, output, benchmark=None):
    snapshot,output=Path(snapshot).resolve(),Path(output).resolve()
    if output.exists():raise FileExistsError('Never overwrite final checks or review decisions')
    manifest=read(snapshot/'manifest.json')
    for name in ('cases','files'):
        if sha256((snapshot/(name+'.jsonl')).read_bytes()).hexdigest()!=manifest[name+'_sha256']:
            raise ValueError('Snapshot index changed')
    files=rows(snapshot/'files.jsonl')
    for ref in files:
        data=inside(snapshot,ref['path']).read_bytes()
        if len(data)!=ref['bytes'] or sha256(data).hexdigest()!=ref['sha256']:raise ValueError('Frozen object changed')
    for rel,expected in manifest['validator_files'].items():
        if sha256((snapshot/rel).read_bytes()).hexdigest()!=expected:raise ValueError('Frozen validator changed')
        if sha256((Path(__file__).parent/Path(rel).name).read_bytes()).hexdigest()!=expected:
            raise ValueError('Use the pinned validator for revalidation')
    cases=rows(snapshot/'cases.jsonl');checks=[];documents={};narratives={}
    previous={r['case_id']:r for r in rows(snapshot/'audit/results.jsonl')}
    for case in cases:
        result=validate_case(snapshot,case);wire=roundtrip(snapshot,case)
        result['response_roundtrip']=wire
        result['machine_eligible']=result['status']=='technical_pass' and not wire['errors']
        result['changed_since_initial_check']=(result['status']!=previous[case['case_id']]['status'] or
                                              result['flags']!=previous[case['case_id']]['flags'])
        checks.append(result)
        if result['machine_eligible']:
            documents[case['case_id']]=(snapshot/case['refs']['source_text']['path']).read_text(encoding='utf-8')
            narratives[case['case_id']]=read(snapshot/case['refs']['source_map']['path'])['passage']['text']
        if len(checks)%500==0:print(json.dumps({'event':'final_check','cases_checked':len(checks)}),flush=True)
    groups=proposed_groups(documents)
    print(json.dumps({'event':'near_duplicate_search','cases':len(narratives)}),flush=True)
    pairs,search=near_duplicates(narratives)
    output.mkdir(parents=True)
    write_rows(output/'final-checks.jsonl',checks)
    write_rows(output/'matter-group-proposals.jsonl',groups)
    write_rows(output/'near-duplicate-proposals.jsonl',pairs)
    write(output/'matter-groups.pending.json',{c['case_id']:None for c in cases})
    write(output/'split-proposal.json',dict(status='pending_human_approval',approved=False,
        primary_task='ViLegalExperts legal QA: existing200 test questions and40 local dev questions',
        proposal='Keep the5401-case source snapshot as candidate retrieval corpus. Do not invent a random case train/dev/test split for legal QA.',
        benchmark_directory=str(benchmark) if benchmark else None,
        benchmark_answers_must_not_enter_index=True,
        case_holdout_policy='If a question derives from a case/matter, exclude that matter across case retrieval/training sources; review unresolved overlaps.',
        ljp_extension='Only if evaluating case prediction: approve matter groups first, then split by matter; use facts-only query without verdict/conviction leakage.',
        excluded_case_ids=None,excluded_group_ids=None,
        unresolved_near_duplicate_pairs=len(pairs),matter_groups_reviewed=False))
    by_id={c['case_id']:c for c in cases}
    with (output/'error-and-review-actions.csv').open('w',newline='',encoding='utf-8-sig') as stream:
        fields=['case_id','machine_eligible','flags','response_errors','next_action','human_review_status','source_file','output_file']
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for r in checks:
            flags=sorted({f['label'] for f in r['flags']});errors=r['response_roundtrip']['errors'];refs=by_id[r['case_id']]['refs']
            action='quarantine_then_investigate' if errors or not r['machine_eligible'] else ('review_source_evidence_before_any_repair' if flags else 'sample_semantic_review')
            writer.writerow(dict(case_id=r['case_id'],machine_eligible=r['machine_eligible'],flags=';'.join(flags),response_errors=';'.join(errors),next_action=action,human_review_status='pending',source_file=str(snapshot/refs['source_text']['path']),output_file=str(snapshot/refs['output']['path'])))
    with (snapshot/'human-review/review.csv').open(encoding='utf-8-sig') as stream:human=list(csv.DictReader(stream))
    entered=sum(bool(r.get('overall','').strip()) for r in human)
    eligibility=[r['case_id'] for r in checks if r['machine_eligible']]
    (output/'machine-eligible-case-ids.txt').write_text(''.join(cid+'\n' for cid in eligibility))
    (output/'no-validator-warning-case-ids.txt').write_text(''.join(r['case_id']+'\n' for r in checks if r['machine_eligible'] and not r['flags']))
    write(output/'kb-input-plan.json',dict(snapshot=str(snapshot),case_ids=eligibility,
        status='candidate_input_only',verified=False,production_ready=False,
        permitted_next='After grouping/split review, build unverified evidence graph and common source corpus',
        requires=['Review100 forms and priority warnings','Approve matter mapping/exclusions','Review law provenance/version inputs'],
        approved_matter_groups=None,approved_split=None))
    report=dict(created_at=datetime.now(timezone.utc).isoformat(),snapshot=str(snapshot),
        snapshot_manifest_sha256=sha256((snapshot/'manifest.json').read_bytes()).hexdigest(),
        frozen_files_verified=len(files),cases_checked=len(checks),machine_eligible=sum(r['machine_eligible'] for r in checks),
        validator_counts=dict(Counter(r['status'] for r in checks)),
        changed_since_initial_check=sum(r['changed_since_initial_check'] for r in checks),
        response_roundtrip_error_counts=dict(Counter(e for r in checks for e in r['response_roundtrip']['errors'])),
        response_models=dict(Counter(r['response_roundtrip'].get('model') for r in checks)),
        cases_with_validator_warnings=sum(bool(r['flags']) for r in checks),
        provisional_matter_groups=len(groups),multi_case_exact_normalized_source_groups=sum(len(g['case_ids'])>1 for g in groups),
        near_duplicate_pairs=len(pairs),near_duplicate_search=search,
        review_csv_decisions_entered=entered,human_review_approved=False,
        automatically_repaired_cases=0,automatically_merged_cases=0,
        stage_c_outputs='proposals_only',production_ready=False,api_called=False,
        next_gate='Human review of evidence, group proposals and split; do not promote candidate inputs to verified KB')
    write(output/'report.json',report)
    return report
