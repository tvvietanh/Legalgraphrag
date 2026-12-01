"""Document-scoped grouping and enforceable candidate-warning policy.

References identify review candidates, never approved matter equivalence.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import csv
import re
import unicodedata

from .pass_snapshot import inside, read, rows, write, write_rows


DOCKET = re.compile(r'(\d{1,4})\s*/\s*((?:19|20)\d{2})\s*/\s*h\s*s\s*[-–]?\s*(s\s*t|p\s*t)',re.I)
DATE = re.compile(r'ngay\s*[: ]*\s*(\d{1,2})\s*(?:/|[-.]|thang)\s*(\d{1,2})\s*(?:/|[-.]|nam)\s*((?:19|20)\d{2})')
RULES = {
    'legal_role_unconfirmed': dict(action='keep_role_as_unverified_candidate', forbidden='assert_legal_role_without_source_review'),
    'numeric_mismatch': dict(action='retain_original_text_and_evidence_flag_numeric_claim', forbidden='auto_convert_or_correct_numbers'),
    'possible_omission': dict(action='mark_coverage_incomplete', forbidden='infer_absence_or_negative_fact_from_missing_extraction'),
    'identity_ambiguity': dict(action='keep_entities_separate_and_queue_identity_review', forbidden='merge_by_similar_name'),
    'duplicate_feature': dict(action='retain_raw_feature_but_do_not_count_as_independent_evidence', forbidden='silently_delete_original_feature'),
    'possible_leakage': dict(action='hold_case_out_of_candidate_corpus_and_graph_until_review', forbidden='use_adjudication_as_current_case_facts'),
}


def ascii_map(text):
    out=[];positions=[]
    for i,char in enumerate(text):
        for c in unicodedata.normalize('NFD',char.casefold().replace('đ','d')):
            if not unicodedata.combining(c):out.append(c);positions.append(i)
    return ''.join(out),positions


def date_after(normal,end):
    m=DATE.search(normal[end:end+160])
    if not m:return None
    try:
        from datetime import date
        return date(int(m[3]),int(m[2]),int(m[1])).isoformat()
    except ValueError:return None


def document_metadata(text):
    normal,positions=ascii_map(text)
    limit=normal.find('nhan danh')
    limit=min(1800,len(normal)) if limit<0 else min(limit,1800)
    found=next((m for m in DOCKET.finditer(normal[:limit])
                if 'ban an' in normal[max(0,m.start()-100):m.start()]),None)
    if found is None:
        return dict(docket=None,decision_date=None,level=None,status='header_identifier_missing',reviewed=False)
    level=found[3].replace(' ','').upper()
    start,end=positions[found.start()],positions[found.end()-1]+1
    court_text=text[:start].strip()[-500:]
    return dict(docket=f'{int(found[1])}/{found[2]}/HS-{level}',decision_date=date_after(normal,found.end()),
        level=level,status='header_identifier_candidate',reviewed=False,
        evidence=dict(start=start,end=end,quote=text[start:end]),court_header_candidate=court_text,
        ascii_docket_start=found.start())


def appeal_links(documents,metadata):
    lookup=defaultdict(list)
    for cid,m in metadata.items():
        if m.get('docket') and m.get('decision_date'):
            lookup[(m['docket'],m['decision_date'])].append(cid)
    links=[];unmatched=[];seen=set()
    for cid,text in documents.items():
        if metadata[cid].get('level')!='PT':continue
        normal,positions=ascii_map(text)
        for match in DOCKET.finditer(normal):
            if match[3].replace(' ','').upper()!='ST':continue
            context=normal[max(0,match.start()-220):match.end()+220]
            # A prior conviction is not an appeal linkage. Never merge either way.
            if ('so tham' not in context or not any(x in context for x in ('khang cao','khang nghi','phuc tham'))
                    or any(x in context for x in ('tien an','tien su'))):continue
            docket=f'{int(match[1])}/{match[2]}/HS-ST';when=date_after(normal,match.end())
            a,b=positions[match.start()],positions[match.end()-1]+1
            evidence=dict(start=max(0,a-220),end=min(len(text),b+220),quote=text[max(0,a-220):min(len(text),b+220)])
            targets=[x for x in lookup.get((docket,when),[]) if x!=cid] if when else []
            base=dict(from_case_id=cid,referenced_docket=docket,referenced_date=when,
                relation='appeal_reference_candidate',evidence=evidence,reviewed=False,
                court_identity_verified=False,automatic_merge=False)
            if not targets:unmatched.append(base)
            for target in targets:
                key=(cid,target,docket,when)
                if key in seen:continue
                seen.add(key);links.append(dict(base,to_case_id=target,ambiguous_target=len(targets)>1))
    return links,unmatched


def case_policy(result):
    flags=result.get('flags',[]);labels=sorted({f['label'] for f in flags})
    unknown=[label for label in labels if label not in RULES]
    hard_hold=('possible_leakage' in labels or bool(unknown) or not result.get('machine_eligible',False))
    annotations=[]
    for flag in flags:
        item=dict(label=flag['label'],field=flag.get('field'),evidence_ids=flag.get('evidence_ids',[]),
            verified=False,review_status='pending',handling=RULES.get(flag['label'],dict(action='hold_unknown_warning_for_review')))
        if flag['label']=='duplicate_feature':item['count_as_independent_evidence']=False
        annotations.append(item)
    return dict(case_id=result['case_id'],candidate_corpus_allowed=not hard_hold,candidate_graph_allowed=not hard_hold,
        verified_graph_allowed=False,legal_verification=False,review_status='pending',
        warning_labels=labels,unknown_warning_labels=unknown,annotations=annotations,
        coverage_incomplete='possible_omission' in labels,merge_entities_by_name=False)


def leakage_guard_groups(case_ids,links):
    """Conservative co-holdout groups; never claims that linked cases are one matter."""
    parent={cid:cid for cid in case_ids}
    def find(cid):
        while parent[cid]!=cid:
            parent[cid]=parent[parent[cid]];cid=parent[cid]
        return cid
    for link in links:
        left,right=link['from_case_id'],link['to_case_id']
        if left not in parent or right not in parent:raise ValueError('Link outside selected scope')
        a,b=find(left),find(right)
        if a!=b:parent[max(a,b)]=min(a,b)
    groups=defaultdict(list)
    for cid in sorted(parent):groups[find(cid)].append(cid)
    mapping={}
    for ids in groups.values():
        key='leakage-guard:'+sha256('\n'.join(ids).encode()).hexdigest()[:24]
        mapping.update({cid:key for cid in ids})
    return mapping


def prepare(snapshot,selection,checks_path,output):
    snapshot,selection,output=map(lambda p:Path(p).resolve(),(snapshot,selection,output))
    if output.exists():raise FileExistsError('Use a new mapping/policy package')
    for filename,expected in read(selection/'manifest.json')['files'].items():
        if sha256(inside(selection,filename).read_bytes()).hexdigest()!=expected:raise ValueError('Changed selection input')
    included=(selection/'included-case-ids.txt').read_text().splitlines()
    excluded=set((selection/'excluded-case-ids.txt').read_text().splitlines())
    if len(included)!=len(set(included)) or set(included)&excluded:raise ValueError('Invalid selection')
    manifest=read(snapshot/'manifest.json')
    if sha256((snapshot/'cases.jsonl').read_bytes()).hexdigest()!=manifest['cases_sha256']:raise ValueError('Changed case index')
    source_cases={c['case_id']:c for c in rows(snapshot/'cases.jsonl')}
    checks_path=Path(checks_path).resolve()
    artifact_manifest=read(checks_path.parent/'artifact-manifest.json')
    expected=next((r['sha256'] for r in artifact_manifest['files'] if r['path']==checks_path.name),None)
    if expected is None or sha256(checks_path.read_bytes()).hexdigest()!=expected:
        raise ValueError('Changed final-check evidence')
    checks={r['case_id']:r for r in rows(checks_path)}
    if not set(included)<=source_cases.keys() or not set(included)<=checks.keys():
        raise ValueError('Selected cases missing from pinned inputs')
    documents={};metadata={};mapping={};warnings=[]
    for cid in included:
        case=source_cases[cid];ref=case['refs']['source_text'];data=inside(snapshot,ref['path']).read_bytes()
        if sha256(data).hexdigest()!=ref['sha256']:raise ValueError('Changed source text')
        text=data.decode('utf-8');documents[cid]=text
        metadata[cid]=dict(case_id=cid,source_ref=ref,**document_metadata(text))
        # Explicit document-scoped IDs cannot be mistaken for reviewed matters.
        mapping[cid]='document-group:'+sha256((cid+'\n'+ref['sha256']).encode()).hexdigest()[:24]
        warnings.append(case_policy(checks[cid]))
    links,external=appeal_links(documents,metadata)
    guards=leakage_guard_groups(included,links)
    output.mkdir(parents=True)
    write(output/'document-groups.provisional.json',mapping)
    write(output/'leakage-guard-groups.json',guards)
    write_rows(output/'document-metadata.jsonl',list(metadata.values()))
    write_rows(output/'case-warning-policy.jsonl',warnings)
    write_rows(output/'appeal-link-proposals.jsonl',links)
    write_rows(output/'unmatched-appeal-references.jsonl',external)
    write(output/'matter-groups.pending.json',{cid:None for cid in included})
    # Null map is deliberately unusable by builders that require reviewed groups.
    policy=dict(version='vnlegal.kb-warning-policy.v1',mode='candidate_only',rules=RULES,
        excluded_case_ids=sorted(excluded),all_assertions_verified=False,unknown_warning_action='hold_case',
        entity_id_namespace='case_id + entity_type + local_entity_id',merge_names_automatically=False,
        document_group_is_not_verified_matter=True,case_prediction_or_matter_split_ready=False,
        leakage_guard_groups_are_only_conservative_co_holdout_constraints=True,
        legal_qa_candidate_corpus_allowed=True,official_benchmark_ready=False,
        provenance_required=['source_sha256','case_id','source_start','source_end','evidence_quote'],
        legal_rules_inferred_from_case_features=False,warning_annotation_does_not_edit_original_output=True,
        human_content_approval=False)
    write(output/'warning-policy.json',policy)
    with (output/'grouping-review.csv').open('w',newline='',encoding='utf-8-sig') as stream:
        fields=['from_case_id','to_case_id','referenced_docket','referenced_date','ambiguous_target','reviewer','reviewed_at','decision_same_matter','notes']
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for link in links:writer.writerow({k:link[k] for k in fields if k in link})
    report=dict(created_at=datetime.now(timezone.utc).isoformat(),selected_cases=len(included),
        user_excluded_cases=sorted(excluded),document_groups=len(set(mapping.values())),
        header_metadata_counts=dict(Counter(m['status'] for m in metadata.values())),
        judgment_level_counts=dict(Counter(m.get('level') or 'unknown' for m in metadata.values())),
        metadata_with_dates=sum(bool(m.get('decision_date')) for m in metadata.values()),
        appeal_link_candidates=len(links),unmatched_appeal_references=len(external),
        leakage_guard_groups=len(set(guards.values())),
        multi_document_leakage_guards=sum(n>1 for n in Counter(guards.values()).values()),
        cases_with_warnings=sum(bool(w['warning_labels']) for w in warnings),
        unique_cases_per_warning=dict(Counter(label for w in warnings for label in w['warning_labels'])),
        candidate_graph_allowed=sum(w['candidate_graph_allowed'] for w in warnings),
        held_cases=sum(not w['candidate_graph_allowed'] for w in warnings),
        verified_matters=0,human_content_review_approved=False,automatic_entity_or_case_merges=0,
        ready_for='Candidate corpus preparation with provisional document groups and warning annotations',
        not_ready_for=['verified legal KB','matter-disjoint case prediction benchmark'],
        api_called=False,original_extractions_modified=False,
        source_snapshot_manifest_sha256=sha256((snapshot/'manifest.json').read_bytes()).hexdigest(),
        selection_manifest_sha256=sha256((selection/'manifest.json').read_bytes()).hexdigest(),
        final_checks_sha256=sha256(Path(checks_path).read_bytes()).hexdigest())
    write(output/'report.json',report)
    write(output/'input-binding.json',dict(snapshot=str(snapshot),selection=str(selection),
        checks_path=str(Path(checks_path).resolve()),group_mapping='document-groups.provisional.json',
        warning_policy='warning-policy.json',case_warning_annotations='case-warning-policy.jsonl',
        must_not_claim_reviewed_matter_groups=True,selected_cases=len(included)))
    return report
