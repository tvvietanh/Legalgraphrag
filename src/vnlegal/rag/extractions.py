"""Stage source-grounded extraction outputs into a common, unreviewed KB.

This builds evidence candidates, never conviction labels or approved law rules.
"""
from collections import Counter
import hashlib
from pathlib import Path
from ..extraction_batch import quality
from ..graph import GraphSnapshot
from .corpus import build_corpus
from .storage import digest, file_digest, inside, read_json, write_json, write_rows


def prepare_extractions(source_workspace, runs, output, *, matter_groups,
                        excluded_case_ids=(), excluded_group_ids=()):
    source_workspace, output = Path(source_workspace).resolve(), Path(output)
    if output.exists():
        raise FileExistsError('Use a new extraction snapshot')
    excluded, groups = set(excluded_case_ids), set(excluded_group_ids)
    graph = GraphSnapshot(metadata=dict(layer='extraction-evidence-candidates', production_ready=False,
        status='requires_fact_label_law_version_review', no_adjudicated_labels_inferred=True))
    docs, feature_rows, seen, counts, inputs = {}, [], set(), Counter(), {}
    for run in runs:
        run = inside(source_workspace, run)
        summary_path = run / 'summary.json'
        summary = read_json(summary_path)
        inputs[str(summary_path.relative_to(source_workspace))] = file_digest(summary_path)
        for row in summary.get('rows', []):
            cid = row.get('case_id')
            if row.get('status') != 'technical_pass':
                counts['not_technical_pass'] += 1
                continue
            if cid in seen:
                counts['duplicate_case'] += 1
                continue
            group = matter_groups.get(cid)
            if not isinstance(group, str) or not group:
                counts['missing_matter_group'] += 1
                continue
            if cid in excluded or group in groups:
                counts['heldout_case_or_matter'] += 1
                continue
            try:
                folder = inside(source_workspace, row['artifact_dir'])
                parsed = read_json(folder / 'output.json')
                mapping_path = run / 'input-cohort/inputs' / cid.replace(':', '-') / 'source-map.json'
                mapping = read_json(mapping_path)
                source = mapping['source']
                source_path = inside(source_workspace, source['uri'])
                text = source_path.read_text()
                sha = hashlib.sha256(text.encode()).hexdigest()
                if file_digest(source_path) != source['sha256']:
                    raise ValueError('Stale source')
                if quality(parsed, mapping['bundle'], text, cid)['status'] != 'technical_pass':
                    raise ValueError('Extraction no longer passes source validation')
            except (OSError, ValueError, KeyError):
                counts['invalid_or_missing_artifacts'] += 1
                continue
            sid = 'source:sha256:' + sha
            if sid in docs and docs[sid]['matter_group_id'] != group:
                counts['shared_source_crosses_matter_groups'] += 1
                continue
            docs.setdefault(sid, dict(source_id=sid, text=text, kind='case', verified=False,
                split='corpus', case_id=cid, matter_group_id=group, source_uri=source['uri'],
                source_file_sha256=source['sha256'], case_ids=[], entity_ids=[]))['case_ids'].append(cid)
            segments = {s['segment_id']: s for s in mapping['bundle']['segments']}
            def provenance(ids):
                evidence = []
                for segment_id in ids:
                    s = segments[segment_id]
                    if text[s['start']:s['end']] != s['text']:
                        raise ValueError('Stale extraction evidence')
                    evidence.append(dict(source_id=sid, text_sha256=sha, start=s['start'], end=s['end'], quote=s['text']))
                return [dict(source_id=sid, case_id=cid, evidence=evidence)]
            base_prov = [dict(source_id=sid, case_id=cid)]
            graph.add_node(dict(id=cid, type='Case', verified=False, provenance=base_prov,
                properties=dict(case_id=cid, matter_group_id=group, split='graph', graph_eligible=True,
                    facts_candidate=mapping['passage']['text'], facts=None, review_status='pending')))
            actor_ids = {}
            for actor in parsed['actors']:
                aid = cid + ':actor:' + actor['actor_id']
                actor_ids[actor['actor_id']] = aid
                prov = provenance(actor['evidence_ids'])
                graph.add_node(dict(id=aid, type='ActorCandidate', verified=False, provenance=prov,
                    properties=dict(case_id=cid, mention_as_written=actor['mention_as_written'], role=actor['role'])))
                graph.add_edge(dict(source=cid, target=aid, type='CASE_HAS_ACTOR_CANDIDATE', verified=False, provenance=prov))
                docs[sid]['entity_ids'].append(aid)
            event_ids = {}
            for event in parsed['events']:
                eid = cid + ':event:' + event['event_id']
                event_ids[event['event_id']] = eid
                prov = provenance(event['evidence_ids'])
                graph.add_node(dict(id=eid, type='EventCandidate', verified=False, provenance=prov,
                    properties=dict(case_id=cid, action_text=event['action_text'], sequence=event['sequence'])))
                graph.add_edge(dict(source=cid, target=eid, type='CASE_HAS_EVENT_CANDIDATE', verified=False, provenance=prov))
                for actor in event['actor_ids']:
                    graph.add_edge(dict(source=actor_ids[actor], target=eid, type='PARTICIPATED_IN_CANDIDATE_EVENT',
                                        verified=False, provenance=prov))
            features = {}
            for dimension, items in parsed['features'].items():
                features[dimension] = [item['text'] for item in items]
                for item in items:
                    fid = cid + ':feature:' + item['feature_id']
                    prov = provenance(item['evidence_ids'])
                    graph.add_node(dict(id=fid, type='FeatureCandidate', verified=False, provenance=prov,
                        properties=dict(case_id=cid, dimension=dimension, text=item['text'])))
                    graph.add_edge(dict(source=cid, target=fid, type='HAS_FEATURE_CANDIDATE', verified=False, provenance=prov))
                    for event in item['event_ids']:
                        graph.add_edge(dict(source=event_ids[event], target=fid, type='SUPPORTS_FEATURE_CANDIDATE',
                                            verified=False, provenance=prov))
            feature_rows.append(dict(case_id=cid, matter_group_id=group, features=features,
                features_verified=False, split='graph', graph_eligible=True, provenance=base_prov))
            seen.add(cid)
            counts['staged_cases'] += 1
    if not docs:
        raise ValueError('No eligible source-grounded extractions; inspect groups, scope and artifacts')
    output.mkdir(parents=True)
    write_rows(output / 'documents.jsonl', sorted(docs.values(), key=lambda d: d['source_id']))
    corpus = build_corpus(docs.values(), output / 'corpus', excluded_case_ids=excluded,
        excluded_group_ids=groups, metadata=dict(source_kind='validated_extraction_candidates'))
    graph.metadata['corpus_snapshot'] = corpus['snapshot_id']
    graph.save(output / 'candidate-graph.json')
    write_rows(output / 'features.jsonl', feature_rows)
    report = dict(status='candidate_not_production_ready', counts=dict(counts), inputs=inputs,
        corpus_snapshot=corpus['snapshot_id'], graph_counts=graph.validate(),
        graph_sha256=file_digest(output / 'candidate-graph.json'), verified=False,
        required_next=['Review facts/evidence and matter grouping', 'Build/review versioned rule graph',
                       'Review ontology features and build pinned embeddings', 'Bind reviewed graph to common corpus'])
    write_json(output / 'manifest.json', report, exclusive=True)
    return report
