"""Local candidate KB layers; lexical diagnostics never masquerade as semantic models."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
import math
from pathlib import Path
import re

from .fact_graph import build_fact_graph
from .graph import GraphSnapshot
from .kb_snapshot import merge_snapshots
from .ontology_graph import build_ontology,feature_text
from .rule_graph import build_rule_graph
from .rag.corpus import load_corpus
from .rag.index import build_index,Retriever,tokens
from .rag.experiment import plan
from .rag.cli import bind_graph
from .rag.storage import digest,file_digest,read_json,read_rows,write_json,write_rows,inside


class LexicalFeatureEmbedding:
    """Signed hashed TF-IDF fit on case features only, without pretrained weights."""
    model_id='vnlegal.lexical-feature-tfidf-signedhash256'
    is_test_double=False
    scientific_status='lexical_diagnostic_not_semantic_embedding'
    def __init__(self,texts,dimensions=256):
        self.dimensions=dimensions
        df=Counter(t for text in texts for t in set(tokens(text)))
        self.idf={t:math.log((1+len(texts))/(1+n))+1 for t,n in sorted(df.items())}
        self.revision=digest(dict(idf=self.idf,dimensions=dimensions,tokenizer='unicode-nfc-word-v1'))
    def embed(self,text):
        vector=[0.0]*self.dimensions
        for term,n in Counter(tokens(text)).items():
            if term not in self.idf:continue
            value=sha256(term.encode()).digest();bucket=int.from_bytes(value[:8],'big')%self.dimensions
            sign=1 if value[8]&1 else -1
            vector[bucket]+=sign*(1+math.log(n))*self.idf[term]
        norm=math.sqrt(sum(v*v for v in vector))
        if not norm:raise ValueError('Empty lexical feature vector')
        return [v/norm for v in vector]


class ExtractivePreview:
    model_id='vnlegal.extractive-community-preview'
    revision='1-representatives-first700chars'
    is_test_double=False
    outputs_verified=False
    def summarize(self,texts,ids):
        return '\n\n'.join(f'Case {cid}: '+text[:700] for cid,text in zip(ids,texts))


def evidence(document,start,end):
    text=document['text']
    if not (type(start) is int and type(end) is int and 0<=start<end<=len(text)):
        raise ValueError('Invalid candidate evidence span')
    return dict(source_id=document['source_id'],text_sha256=document['text_sha256'],start=start,end=end,quote=text[start:end])


def fact_layer(documents,records):
    by_case={d['case_id']:d for d in documents if d['kind']=='case'}
    if set(by_case)!={r['case_id'] for r in records}:raise ValueError('Extraction/corpus case scope mismatch')
    cases=[];features=[]
    for r in records:
        cid=r['case_id'];d=by_case[cid];span=r['passage']
        ev=evidence(d,span['source_start'],span['source_end'])
        if ev['quote']!=span['text']:raise ValueError('Facts passage changed')
        prov=[dict(source_id=d['source_id'],case_id=cid,evidence=[ev])]
        cases.append(dict(case_id=cid,source_id=d['source_id'],matter_group_id=d['matter_group_id'],
            facts_candidate=span['text'],candidate_evidence=[ev],provenance=prov,
            review_status='pending',split='graph',graph_eligible=True))
        features.append(dict(case_id=cid,features={k:[f['text'] for f in values] for k,values in r['output']['features'].items()},
            features_verified=False,split='graph',graph_eligible=True,provenance=prov))
    graph=build_fact_graph(cases,mode='candidate')
    for r in records:
        cid=r['case_id'];d=by_case[cid];parsed=r['output'];segments={s['segment_id']:s for s in r['bundle']['segments']}
        def provenance(item):
            spans=[]
            for sid in item['evidence_ids']:
                s=segments[sid];ev=evidence(d,s['start'],s['end'])
                if ev['quote']!=s['text']:raise ValueError('Entity evidence changed')
                spans.append(ev)
            return [dict(source_id=d['source_id'],case_id=cid,evidence=spans)]
        def add(identifier,kind,properties,prov):
            graph.add_node(dict(id=identifier,type=kind,properties=dict(properties,case_id=cid,review_status='pending'),provenance=prov,verified=False))
        def edge(a,b,kind,prov):graph.add_edge(dict(source=a,target=b,type=kind,properties={},provenance=prov,verified=False))
        actor_ids={a['actor_id']:cid+':actor:'+a['actor_id'] for a in parsed['actors']}
        event_ids={e['event_id']:cid+':event:'+e['event_id'] for e in parsed['events']}
        for a in parsed['actors']:
            prov=provenance(a);aid=actor_ids[a['actor_id']]
            add(aid,'ActorCandidate',a,prov);edge(cid,aid,'CASE_HAS_ACTOR_CANDIDATE',prov)
        for e in parsed['events']:
            prov=provenance(e);eid=event_ids[e['event_id']]
            add(eid,'EventCandidate',e,prov);edge(cid,eid,'CASE_HAS_EVENT_CANDIDATE',prov)
            for actor in e['actor_ids']:edge(actor_ids[actor],eid,'PARTICIPATED_IN_CANDIDATE_EVENT',prov)
        for dimension,items in parsed['features'].items():
            for f in items:
                prov=provenance(f);fid=cid+':feature:'+f['feature_id']
                add(fid,'FeatureCandidate',dict(f,dimension=dimension),prov);edge(cid,fid,'HAS_FEATURE_CANDIDATE',prov)
                for event in f['event_ids']:edge(event_ids[event],fid,'SUPPORTS_FEATURE_CANDIDATE',prov)
    graph.metadata.update(corpus_case_count=len(cases),all_entities_case_namespaced=True,
        matter_groups_reviewed=False,legal_labels_inferred=False)
    return graph,features


def literal_rule_layer(documents):
    laws=[];notes=[];sources={d['source_id']:d['text'] for d in documents if d['kind']=='law'}
    for d in documents:
        if d['kind']!='law':continue
        sid=d['source_id'];text=d['text']
        base=dict(law_document_id=d['document_id'],law_version_id=d['law_version'],article_number=d['article'],
            review_status='pending',temporal_status='unreviewed',effective_from=None,effective_to=None,
            provenance=[dict(source_id=sid)],verified=False)
        if d.get('legal_unit_spans'):
            for u in d['legal_unit_spans']:
                row=dict(base,article_version_id='compact:'+u['unit_id'],text=text[u['start']:u['end']],
                    evidence=[evidence(d,u['start'],u['end'])])
                if u['type']=='article':
                    if row['article_version_id']!=sid:raise ValueError('Restored law root ID mismatch')
                    row['title']=d.get('title')
                else:
                    row.update(parent_article_version_id='compact:'+u['parent_id'],clause_number=u['clause'])
                    if u['type']=='point':row['point_number']=u['point']
                laws.append(row)
            continue
        laws.append(dict(base,article_version_id=sid,text=text,title=d.get('title'),evidence=[evidence(d,0,len(text))]))
        clauses=list(re.finditer(r'(?m)^[ \t]*(\d{1,2})\.[ \t]+',text))
        if len({m[1] for m in clauses})!=len(clauses):
            notes.append(dict(source_id=sid,reason='ambiguous_repeated_clause_labels'));continue
        for index,m in enumerate(clauses):
            end=clauses[index+1].start() if index+1<len(clauses) else len(text)
            identifier=sid+':literal-clause:'+m[1]
            laws.append(dict(base,article_version_id=identifier,parent_article_version_id=sid,clause_number=m[1],
                text=text[m.start():end],evidence=[evidence(d,m.start(),end)]))
            points=list(re.finditer(r'(?m)^[ \t]*([a-zđ])\)[ \t]+',text[m.start():end]))
            if len({p[1] for p in points})!=len(points):
                notes.append(dict(source_id=sid,reason='ambiguous_repeated_point_labels',clause=m[1]));continue
            for j,p in enumerate(points):
                start=m.start()+p.start();stop=m.start()+points[j+1].start() if j+1<len(points) else end
                laws.append(dict(base,article_version_id=identifier+':literal-point:'+p[1],parent_article_version_id=identifier,
                    clause_number=m[1],point_number=p[1],text=text[start:stop],evidence=[evidence(d,start,stop)]))
    graph=build_rule_graph(laws,sources=sources,mode='candidate')
    graph.metadata.update(literal_parse_notes=notes,checklist_coverage=0,
        applicability_inferred=False,law_effective_dates_verified=False,
        hierarchy_status='literal_label_candidates_not_legally_reviewed')
    return graph


def bind_statistical_provenance(graph,case_sources):
    """Attach corpus source lineage to similarity/community methods, without approval."""
    def case_ids(record):
        values=set(record.get('properties',{}).get('members',[]))
        if record.get('id') in case_sources:values.add(record['id'])
        if record.get('properties',{}).get('case_id'):values.add(record['properties']['case_id'])
        for endpoint in ('source','target'):
            if record.get(endpoint) in graph.nodes:values.update(case_ids(graph.nodes[record[endpoint]]))
        return values&set(case_sources)
    for record in list(graph.nodes.values())+list(graph.edges.values()):
        prov=[]
        for p in record['provenance']:
            if 'source_id' in p:prov.append(p);continue
            ids=set(p.get('case_ids',p.get('feature_case_ids',[]))) or case_ids(record)
            if not ids or not ids<=set(case_sources):raise ValueError('Statistical lineage is not bound to cases')
            prov.extend(dict(p,source_id=case_sources[cid]) for cid in sorted(ids))
        record['provenance']=prov
    graph.validate()


def build(root,package,benchmark,output,*,ontology_embedding=None):
    root=Path(root).resolve();package=inside(root,package);benchmark=inside(root,benchmark);output=inside(root,output)
    if output.exists():raise FileExistsError('Use a new KB snapshot')
    pm=read_json(package/'manifest.json')
    for rel,expected in pm['files'].items():
        if file_digest(inside(package,rel))!=expected:raise ValueError('Changed common corpus package')
    corpus=package/'corpus';cm,documents,chunks=load_corpus(corpus)
    records=list(read_rows(package/'extraction-records.jsonl'))
    expected={d['case_id'] for d in documents if d['kind']=='case'}
    if expected!={r['case_id'] for r in records}:raise ValueError('Graph inputs differ from corpus scope')
    output.mkdir(parents=True)
    print(json.dumps({'event':'build_fact','cases':len(records)}),flush=True)
    fact,features=fact_layer(documents,records);fact.save(output/'fact-candidate.json')
    write_rows(output/'features-candidate.jsonl',features)
    print(json.dumps({'event':'build_rule'}),flush=True)
    rule=literal_rule_layer(documents);rule.save(output/'rule-candidate.json')
    embedding=ontology_embedding or LexicalFeatureEmbedding([feature_text(r['features']) for r in features])
    if ontology_embedding is None:
        write_json(output/'lexical-feature-model.json',dict(model_id=embedding.model_id,revision=embedding.revision,
            dimensions=embedding.dimensions,idf=embedding.idf,scientific_status=embedding.scientific_status),exclusive=True)
    else:
        write_json(output/'semantic-feature-model.json',dict(model_id=embedding.model_id,revision=embedding.revision,
            scientific_status='candidate_semantic_feature_embeddings'),exclusive=True)
        many=getattr(embedding,'embed_many',None)
        if many:many([feature_text(r['features']) for r in features])
    print(json.dumps({'event':'build_ontology','embedding':embedding.model_id,'paid_api':False}),flush=True)
    ontology=build_ontology(fact,features,embedding,ExtractivePreview(),k=3,production=False)
    bind_statistical_provenance(ontology,{d['case_id']:d['source_id'] for d in documents if d['kind']=='case'})
    ontology.metadata.update(scientific_status=getattr(embedding,'scientific_status','candidate_semantic_feature_embeddings'),
        summary_kind='extractive_preview_no_LLM',semantic_embedding_configured=ontology_embedding is not None)
    ontology.save(output/'ontology-candidate.json')
    merged=merge_snapshots([output/'fact-candidate.json',output/'rule-candidate.json',output/'ontology-candidate.json'])
    merged.save(output/'merged-candidate.json')
    write_json(output/'source-map.json',{},exclusive=True)
    bind_graph(output/'merged-candidate.json',corpus,output/'source-map.json',output/'bound-candidate.json')
    print(json.dumps({'event':'build_tfidf_index','chunks':len(chunks)}),flush=True)
    build_index(corpus,output/'index')
    retriever=Retriever(corpus,output/'index');bound=GraphSnapshot.load(output/'bound-candidate.json')
    experiment,queries=plan(retriever,benchmark,split='dev',variants=('vector','naive-graph','graph-agent1','graph-agent2','graph-agent3','legalgraphrag'),graph=bound)
    write_json(output/'experiment-readiness.json',experiment,exclusive=True)
    smoke=[]
    for q in queries[:5]:
        for use_graph in (False,True):
            contexts=retriever.retrieve(q['question'],top_k=5,graph=use_graph)
            for c in contexts:
                source=retriever.sources[c['source_id']]
                if source['text'][c['start']:c['end']]!=c['text']:raise ValueError('Smoke retrieval evidence mismatch')
            smoke.append(dict(query_id=q['query_id'],variant='naive-graph' if use_graph else 'vector',
                results=len(contexts),source_ids=[c['source_id'] for c in contexts],api_called=False))
    write_rows(output/'retrieval-smoke.jsonl',smoke)
    report=dict(corpus_snapshot=cm['snapshot_id'],case_documents=len(records),law_documents=sum(d['kind']=='law' for d in documents),
        chunks=len(chunks),fact=fact.validate(),rule=rule.validate(),ontology=ontology.validate(),merged=bound.validate(),
        ontology_clusters=ontology.metadata['cluster_count'],ontology_k=3,index_backend='tfidf',
        semantic_embedding_configured=ontology_embedding is not None,community_summaries='extractive_preview_no_generation',
        candidate_only=True,production_ready=False,law_checklists_reviewed=0,
        layer_node_types={name:dict(Counter(n['type'] for n in graph.nodes.values())) for name,graph in [('fact',fact),('rule',rule),('ontology',ontology)]},
        smoke_queries=min(5,len(queries)),smoke_retrievals=len(smoke),api_called=False,
        experiment_readiness=experiment['readiness'],
        dependencies={name:version(name) for name in ('networkx','numpy','scipy')})
    write_json(output/'report.json',report,exclusive=True)
    return report
