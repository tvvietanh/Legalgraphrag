"""Source-linked context and paired feature experiments; no legal gold claims."""
from collections import Counter
import hashlib
import re
from jsonschema import Draft202012Validator
from .segmented_evidence import segment_passage

DIMENSIONS=('defendant_info','criminal_acts','victim_property_details','intent_remorse')


def context_bundle(passage, source):
    base=segment_passage(passage,source)
    kept=[];excluded=[]
    cues=('cáotrạng','truytố','việnkiểmsát','đềnghị','tuyênphạt','hộiđồngxétxử','tạiphiêntòa','tạiphiêntoà')
    for i,row in enumerate(base['segments']):
        compact=''.join(c.lower() for c in row['text'] if c.isalnum())
        hits=[cue for cue in cues if cue in compact]
        if re.search(r'\bĐiều\s+\d',row['text'],re.I):hits.append('numbered_legal_article')
        if hits:
            excluded.append({**row,'reasons':hits});continue
        kept.append({**row,'order':i,'paragraph_id':'p'+str(source.count('\n\n',passage['source_start'],row['start'])+1)})
    indices={r['order']:r['segment_id'] for r in kept}
    for row in kept:
        row['previous_id']=indices.get(row['order']-1)
        row['next_id']=indices.get(row['order']+1)
    return {**base,'segments':kept,'excluded':excluded,'leakage_freedom_verified':False,
            'policy':'rule_based_candidate_filter_no_decision_input'}


def extraction_schema(case_id):
    string={'type':'string','minLength':1}
    ids={'type':'array','items':string,'minItems':1,'maxItems':3,'uniqueItems':True}
    def obj(properties,required=None):
        return {'type':'object','properties':properties,'required':required or list(properties),'additionalProperties':False}
    def array(item,maximum):return {'type':'array','items':item,'maxItems':maximum}
    actor=obj({'actor_id':string,'mention_as_written':string,
        'role':{'enum':['accused','victim','other','unclear']},'evidence_ids':ids})
    event=obj({'event_id':string,'actor_ids':{'type':'array','items':string,'uniqueItems':True},
        'action_text':string,'sequence':{'type':'integer','minimum':1},
        'object_as_written':string,'time_as_written':string,'evidence_ids':ids},
        ['event_id','actor_ids','action_text','sequence','evidence_ids'])
    feature=obj({'feature_id':string,'text':string,
        'event_ids':{'type':'array','items':string,'uniqueItems':True},'evidence_ids':ids})
    unknown=obj({'field':string,'reason':string})
    return obj({'case_id':{'const':case_id},'actors':array(actor,12),'events':array(event,16),
        'features':obj({k:array(feature,8) for k in DIMENSIONS}),
        'unknowns':array(unknown,16),'warnings':array(string,16)})


def critique_schema(case_id):
    return {'type':'object','properties':{
        'revision':extraction_schema(case_id),
        'changes':{'type':'array','maxItems':24,'items':{'type':'object','properties':{
            'kind':{'enum':['added','removed','merged','corrected']},
            'target_id':{'type':'string','minLength':1},'reason':{'type':'string','minLength':1},
            'evidence_ids':{'type':'array','maxItems':3,'uniqueItems':True,'items':{'type':'string'}}},
            'required':['kind','target_id','reason','evidence_ids'],'additionalProperties':False}}},
        'required':['revision','changes'],'additionalProperties':False}


def validate_extraction(value,bundle,source,case_id):
    Draft202012Validator(extraction_schema(case_id)).validate(value)
    if hashlib.sha256(source.encode()).hexdigest()!=bundle['source_sha256']:raise ValueError('Source changed')
    segments={r['segment_id']:r for r in bundle['segments']}
    actors={};events={};ids=set();spans=[];pending=[];feature_texts=[]
    def support(row):
        selected=[]
        for sid in row['evidence_ids']:
            if sid not in segments:raise ValueError('Unknown or excluded source segment')
            seg=segments[sid]
            if source[seg['start']:seg['end']]!=seg['text']:raise ValueError('Stale segment')
            selected.append(seg);spans.append((seg['start'],seg['end']))
        return selected
    def identify(identifier):
        if identifier in ids:raise ValueError('Duplicate entity/feature ID')
        ids.add(identifier)
    def literal(text,selected):
        if not any(text in r['text'] for r in selected):raise ValueError('Unsupported literal')
    for actor in value['actors']:
        identify(actor['actor_id']);selected=support(actor);literal(actor['mention_as_written'],selected)
        actors[actor['actor_id']]=actor
    for event in value['events']:
        identify(event['event_id']);selected=support(event)
        if not set(event['actor_ids'])<=set(actors):raise ValueError('Event references unknown actor')
        for field in ['object_as_written','time_as_written']:
            if field in event:literal(event[field],selected)
        events[event['event_id']]=event
    for dimension,features in value['features'].items():
        for index,feature in enumerate(features):
            identify(feature['feature_id']);selected=support(feature)
            if not set(feature['event_ids'])<=set(events):raise ValueError('Feature references unknown event')
            feature_texts.append(re.sub(r'\W+','',feature['text'].casefold()))
            pending.append({'subject_id':case_id,'field':f'/features/{dimension}/{index}',
                'feature_id':feature['feature_id'],'status':'needs_semantic_review',
                'evidence':[{'segment_id':s['segment_id'],'start':s['start'],'end':s['end'],
                    'line_start':source.count('\n',0,s['start'])+1,
                    'line_end':source.count('\n',0,s['end']-1)+1} for s in selected]})
    counts=Counter(feature_texts)
    return {'status':'technical_checks_passed','verified':False,'semantic_review_required':True,
        'actor_count':len(actors),'event_count':len(events),'feature_count':len(feature_texts),
        'exact_normalized_duplicate_features':sum(n-1 for n in counts.values()),
        'distinct_support_spans':len(set(spans)),
        'mean_support_span_characters':sum(b-a for a,b in spans)/len(spans) if spans else 0,
        'unknown_count':len(value['unknowns']),'pending':pending}


def change_metrics(before,after):
    def feature_map(value):return {f['feature_id']:f for group in value['features'].values() for f in group}
    a,b=feature_map(before),feature_map(after)
    return {'added_feature_ids':sorted(set(b)-set(a)),'removed_feature_ids':sorted(set(a)-set(b)),
            'modified_feature_ids':sorted(k for k in set(a)&set(b) if a[k]!=b[k]),
            'semantic_improvement_verified':False}
