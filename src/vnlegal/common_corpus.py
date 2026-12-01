"""Build a conservative candidate corpus and retain deferred inputs by reference."""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

from .pass_snapshot import inside,read,rows,write,write_rows
from .rag.corpus import build_corpus,load_corpus


def verify_manifest(directory):
    manifest=read(directory/'manifest.json')
    for name,expected in manifest['files'].items():
        if sha256(inside(directory,name).read_bytes()).hexdigest()!=expected:
            raise ValueError('Changed pinned input: '+name)
    return manifest


def partition(ids,metadata,annotations,excluded=()):
    if len(ids)!=len(set(ids)):raise ValueError('Duplicate selected case ID')
    excluded=set(excluded)
    if set(ids)&excluded:raise ValueError('Excluded case in active input selection')
    selected=[];deferred_metadata=[];deferred_warning=[]
    for cid in sorted(ids):
        if cid not in metadata or cid not in annotations:raise ValueError('Missing metadata or warning policy')
        m,a=metadata[cid],annotations[cid]
        if not m.get('docket') or not m.get('decision_date'):deferred_metadata.append(cid)
        elif (a.get('warning_labels') or not a.get('candidate_graph_allowed',False)
                or not a.get('candidate_corpus_allowed',False)):deferred_warning.append(cid)
        else:selected.append(cid)
    return selected,deferred_metadata,deferred_warning


def build(root,snapshot,selection,policy,laws,output,deferred):
    root=Path(root).resolve()
    snapshot,selection,policy,laws,output,deferred=[inside(root,p) for p in (snapshot,selection,policy,laws,output,deferred)]
    if output.exists() or deferred.exists():raise FileExistsError('Use new corpus and deferred directories')
    selection_manifest=verify_manifest(selection);policy_manifest=verify_manifest(policy)
    law_manifest=read(laws/'manifest.json')
    if sha256((laws/'documents.jsonl').read_bytes()).hexdigest()!=law_manifest['files']['documents.jsonl']:
        raise ValueError('Changed law corpus')
    sm=read(snapshot/'manifest.json')
    if sha256((snapshot/'cases.jsonl').read_bytes()).hexdigest()!=sm['cases_sha256']:raise ValueError('Changed frozen cases')
    ids=(selection/'included-case-ids.txt').read_text().splitlines()
    excluded=set((selection/'excluded-case-ids.txt').read_text().splitlines())
    cases={r['case_id']:r for r in rows(snapshot/'cases.jsonl')}
    metadata={r['case_id']:r for r in rows(policy/'document-metadata.jsonl')}
    annotations={r['case_id']:r for r in rows(policy/'case-warning-policy.jsonl')}
    groups=read(policy/'document-groups.provisional.json');guards=read(policy/'leakage-guard-groups.json')
    selected,missing,warnings=partition(ids,metadata,annotations,excluded)
    if not selected:raise ValueError('No complete-metadata cases without validator flags')
    docs=[];extractions=[];source_ids=set()
    def frozen(case,role):
        ref=case['refs'][role];path=inside(snapshot,ref['path']);data=path.read_bytes()
        if sha256(data).hexdigest()!=ref['sha256']:raise ValueError('Changed frozen '+role)
        return path,data
    for cid in selected:
        c=cases[cid];source_path,raw=frozen(c,'source_text')
        _,mapping_raw=frozen(c,'source_map');_,output_raw=frozen(c,'output')
        import json
        mapping,parsed=json.loads(mapping_raw),json.loads(output_raw)
        text=raw.decode('utf-8');source_hash=sha256(raw).hexdigest();sid='source:sha256:'+source_hash
        if sid in source_ids:raise ValueError('Resolve shared case source before corpus build')
        source_ids.add(sid)
        if mapping['source']['sha256']!=source_hash:raise ValueError('Source mapping mismatch')
        entities=[cid+':actor:'+a['actor_id'] for a in parsed['actors']]
        entities += [cid+':event:'+e['event_id'] for e in parsed['events']]
        entities += [cid+':feature:'+f['feature_id'] for values in parsed['features'].values() for f in values]
        passage=mapping['passage']
        if text[passage['source_start']:passage['source_end']]!=passage['text']:raise ValueError('Changed source span')
        docs.append(dict(source_id=sid,text=text,kind='case',verified=False,split='corpus',case_id=cid,case_ids=[cid],
            matter_group_id=groups[cid],matter_group_status='provisional_document_scope',leakage_guard_group_id=guards[cid],
            entity_ids=entities,source_file_sha256=source_hash,frozen_source_object=str(source_path.relative_to(root)),
            facts_candidate=passage['text'],facts_source_span=dict(start=passage['source_start'],end=passage['source_end']),
            judgment_docket_candidate=metadata[cid]['docket'],judgment_date_candidate=metadata[cid]['decision_date'],
            header_metadata_verified=False,review_status='pending',warning_labels=[]))
        extractions.append(dict(case_id=cid,source_id=sid,matter_group_id=groups[cid],
            matter_group_status='provisional_document_scope',leakage_guard_group_id=guards[cid],
            output=parsed,bundle=mapping['bundle'],passage=passage,warning_annotation=annotations[cid],
            verified=False,human_review_status='pending'))
    law_docs=rows(laws/'documents.jsonl')
    if any(d.get('kind')!='law' for d in law_docs):raise ValueError('Expected law source documents only')
    # Original source IDs and verification flags are retained for benchmark qrels.
    docs.extend(law_docs)
    output.mkdir(parents=True);deferred.mkdir(parents=True)
    all_held=set(missing)|set(warnings)|excluded
    corpus=build_corpus(docs,output/'corpus',excluded_case_ids=all_held,
        metadata=dict(scope='priority_candidate_legal_qa_corpus',case_selection='complete_header_metadata_and_no_validator_flags',
            source_snapshot_manifest_sha256=sha256((snapshot/'manifest.json').read_bytes()).hexdigest(),
            law_documents_sha256=law_manifest['files']['documents.jsonl'],matter_groups_verified=False,
            production_ready=False,case_prediction_ready=False,benchmark_gold_not_indexed=True))
    write_rows(output/'extraction-records.jsonl',extractions)
    write_rows(output/'warning-annotations.jsonl',[annotations[cid] for cid in selected])
    def waiting(cid,reason):
        c=cases[cid]
        return dict(case_id=cid,kb_selection_status=reason,extraction_status='technical_pass',
            source_snapshot=str(snapshot.relative_to(root)),refs=c['refs'],
            metadata=metadata.get(cid),warning_policy=annotations.get(cid),human_review_status='pending',files_deleted=False)
    write_rows(deferred/'metadata-pending.jsonl',[waiting(cid,'deferred_metadata') for cid in missing])
    write_rows(deferred/'warnings-pending.jsonl',[waiting(cid,'deferred_warning_review') for cid in warnings])
    write_rows(deferred/'previously-excluded.jsonl',[dict(case_id=cid,reason='user_exclusion',source_snapshot=str(snapshot.relative_to(root)),refs=cases[cid]['refs'],files_deleted=False) for cid in sorted(excluded)])
    sel=output/'selection';sel.mkdir()
    (sel/'included-case-ids.txt').write_text(''.join(cid+'\n' for cid in selected))
    (sel/'excluded-case-ids.txt').write_text(''.join(cid+'\n' for cid in sorted(all_held)))
    write(sel/'selection-reasons.json',dict(priority_case_ids=selected,deferred_metadata=missing,deferred_warning_review=warnings,
        user_excluded=sorted(excluded),policy='Choose the most conservative complete-metadata/no-validator-flag subset first; all others retained'))
    write(sel/'kb-input-plan.json',dict(snapshot=str(snapshot),case_ids=selected,excluded_case_ids=sorted(all_held),
        permanently_user_excluded_case_ids=sorted(excluded),deferred_reference_directory=str(deferred),
        status='priority_candidate_only',verified=False,production_ready=False,approved_matter_groups=None,approved_split=None))
    write(sel/'manifest.json',dict(schema_version='vnlegal.kb-selection.v2',selected_cases=len(selected),
        original_snapshot_cases=len(cases),previous_selection_cases=len(ids),deferred_cases=len(missing)+len(warnings),
        files={f.name:sha256(f.read_bytes()).hexdigest() for f in sel.iterdir() if f.is_file()}))
    write(output/'input-binding.json',dict(snapshot=str(snapshot.relative_to(root)),selection=str(selection.relative_to(root)),
        policy=str(policy.relative_to(root)),law_sources=str(laws.relative_to(root)),
        selection_manifest_sha256=sha256((selection/'manifest.json').read_bytes()).hexdigest(),
        policy_manifest_sha256=sha256((policy/'manifest.json').read_bytes()).hexdigest(),
        original_case_ids_removed_from_priority_only=True,no_original_files_deleted=True))
    report=dict(created_at=datetime.now(timezone.utc).isoformat(),source_cases=len(cases),previous_selection_cases=len(ids),
        priority_cases=len(selected),deferred_metadata_cases=len(missing),deferred_warning_cases=len(warnings),
        user_excluded_cases=len(excluded),law_documents=len(law_docs),corpus_documents=corpus['documents'],
        chunks=corpus['chunks'],corpus_snapshot=corpus['snapshot_id'],
        priority_workspace_counts=dict(Counter(cases[cid]['origin']['workspace'] for cid in selected)),
        legal_verification=False,header_metadata_human_reviewed=False,reviewed_matter_groups=False,
        law_temporal_status_counts=dict(Counter(d.get('temporal_status','unknown') for d in law_docs)),
        production_ready=False,api_called=False,original_files_deleted=0,
        limitations=['Prioritized subset is not random or representative of all cases.',
            'Absence of validator flags does not prove legal or semantic correctness.',
            'Case groups are provisional document groups; law versions remain as originally labelled.',
            'Common corpus only; no embeddings, graph inference or paid benchmark generation performed.'])
    write(output/'report.json',report)
    write(deferred/'report.json',dict(metadata_pending=len(missing),warning_pending=len(warnings),user_excluded=len(excluded),
        original_files_deleted=0,source_snapshot=str(snapshot.relative_to(root)),restoration='Select IDs from these catalogs in a new version after review; no restore/copy of originals needed'))
    # Validate persisted output, not just in-memory counts.
    _,loaded_docs,loaded_chunks=load_corpus(output/'corpus')
    by_source={d['source_id']:d for d in loaded_docs}
    for chunk in loaded_chunks:
        d=by_source[chunk['source_id']]
        if d['text'][chunk['start']:chunk['end']]!=chunk['text']:raise ValueError('Invalid chunk source span')
    if {d['case_id'] for d in loaded_docs if d['kind']=='case'}!=set(selected):raise ValueError('Case scope mismatch')
    return report
