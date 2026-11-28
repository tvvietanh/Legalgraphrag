"""Conservative narrative boundaries and source-linked candidate quality checks."""
import hashlib
import re
import unicodedata
from collections import Counter
from jsonschema import Draft202012Validator
from .context_experiment import extraction_schema, validate_extraction

STOP_CUES=('caotrang','vienkiemsat','truyto','taiphientoa','loinoisaucung',
           'hoidongxetxu','quyetdinh','tuyenphat','xuphatbicao','nhanthay','xetthay',
           'vetranhluan','vetranhtung','laphuhop','truycuutrachnhiemhinhsu',
           'hinhphatbosung','mienhinhphat')


def compact_map(text):
    chars=[];positions=[]
    for i,c in enumerate(text):
        for d in unicodedata.normalize('NFD',c.lower().replace('đ','d')):
            if d.isalnum():chars.append(d);positions.append(i)
    return ''.join(chars),positions


def narrative_region(passage,source):
    a,b=passage['source_start'],passage['source_end']
    if not 0<=a<b<=len(source) or source[a:b]!=passage['text']:
        raise ValueError('Stale facts source')
    text=source[a:b];compact,pos=compact_map(text);start=0
    heading=compact.find('noidungvuan')
    if 0<=heading<2500:
        start=pos[heading+len('noidungvuan')-1]+1
        while start<len(text) and (text[start].isspace() or text[start]==':'):start+=1
    elif any(c in compact[:500] for c in ('conghoaxahoichunghia','doclaptudohanhphuc','toaan nhandan'.replace(' ',''))):
        raise ValueError('Document header without clear narrative heading')
    compact,pos=compact_map(text[start:]);base=start
    # A prosecution lead-in ending "như sau:" is metadata, not narrative.
    intro=compact.find('nhusau')
    if 0<=intro<300 and any(c in compact[:intro] for c in ('truyto','caotrang','vienkiemsat')):
        colon=text.find(':',base+pos[intro+5]+1)
        if colon>=0 and colon-(base+pos[intro+5])<20:start=colon+1
    compact,pos=compact_map(text[start:]);hits=[]
    for cue in STOP_CUES:
        index=compact.find(cue)
        if index>=0:hits.append((start+pos[index],cue))
    end,reason=min(hits) if hits else (len(text),None)
    # Drop the whole paragraph containing the earliest prohibited cue.
    # This is intentionally conservative, and may remove a mixed paragraph.
    if reason:
        previous=list(re.finditer(r'\n\s*\n',text[start:end]))
        end=start+previous[-1].end() if previous else start
    while start<end and text[start].isspace():start+=1
    while end>start and text[end-1].isspace():end-=1
    excluded=[]
    if start:excluded.append({'start':a,'end':a+start,'reason':'prosecution_lead_in'})
    if end<len(text):excluded.append({'start':a+end,'end':b,'reason':reason or 'trailing_whitespace'})
    if end<=start or len(text[start:end])<300:
        raise ValueError('No sufficiently clear narrative region')
    return {'case_id':passage['case_id'],'source_start':a+start,'source_end':a+end,
            'text':text[start:end]},excluded


def narrative_segments(passage,source,max_chars=400):
    """Prefer sentences; never split numeric punctuation, names or long tokens."""
    a,b=passage['source_start'],passage['source_end'];text=source[a:b]
    if text!=passage['text']:raise ValueError('Stale narrative')
    rows=[]
    # Sentence punctuation only splits when followed by whitespace and a new
    # uppercase sentence; decimal/date punctuation without spaces stays intact.
    cuts=[a]+[a+m.end() for m in re.finditer(r'\n\s*\n|(?<=[.!?;])\s+(?=[A-ZÀ-ỸĐ])|(?<=[a-zà-ỹđ])[,;:]\s+',text)]+[b]
    pending=None
    for left,right in zip(cuts,cuts[1:]):
        while left<right and source[left].isspace():left+=1
        while right>left and source[right-1].isspace():right-=1
        if left==right:continue
        if pending and right-pending[0]<=max_chars and '\n\n' not in source[pending[1]:left]:
            pending=(pending[0],right)
        else:
            if pending:rows.append(pending)
            pending=(left,right)
    if pending:rows.append(pending)
    result=[]
    for i,(left,right) in enumerate(rows):
        if right-left>1600:raise ValueError('Oversized sentence requires separate segmentation')
        result.append({'segment_id':f's{i+1:04d}','start':left,'end':right,'text':source[left:right],
            'paragraph_id':'p'+str(source.count('\n\n',a,left)+1),'order':i,
            'previous_id':f's{i:04d}' if i else None,
            'next_id':f's{i+2:04d}' if i+1<len(rows) else None})
    return {'source_sha256':hashlib.sha256(source.encode()).hexdigest(),'source_start':a,
            'source_end':b,'segments':result,'excluded':[], 'leakage_freedom_verified':False}


def quality(value,bundle,source,cid):
    issues=[]
    for e in Draft202012Validator(extraction_schema(cid)).iter_errors(value):
        issues.append({'label':'schema_error','field':'/'+ '/'.join(map(str,e.absolute_path)),
                       'rule':e.validator})
    if issues:return {'status':'validation_failed','flags':issues,'verified':False}
    segments={s['segment_id']:s for s in bundle['segments']}
    actors={r['actor_id'] for r in value['actors']};events={r['event_id'] for r in value['events']};seen_ids={}
    groups=[('actors',value['actors']),('events',value['events'])]+[
        ('features/'+k,g) for k,g in value['features'].items()]
    for kind,rows in groups:
        for i,row in enumerate(rows):
            field=f'/{kind}/{i}';identifier=row.get('actor_id',row.get('event_id',row.get('feature_id')))
            if identifier in seen_ids:issues.append({'label':'duplicate_id','field':field,'same_as':seen_ids[identifier]})
            seen_ids[identifier]=field
            invalid=[sid for sid in row['evidence_ids'] if sid not in segments]
            if invalid:issues.append({'label':'unknown_reference','field':field+'/evidence_ids','values':invalid});continue
            for key in ['mention_as_written','object_as_written','time_as_written']:
                if key in row and not any(row[key] in segments[sid]['text'] for sid in row['evidence_ids']):
                    issues.append({'label':'unsupported_literal','field':field+'/'+key,
                                   'evidence_ids':row['evidence_ids']})
            for key,known in [('actor_ids',actors),('event_ids',events)]:
                unknown=sorted(set(row.get(key,[]))-known)
                if unknown:issues.append({'label':'unknown_reference','field':field+'/'+key,'values':unknown})
    if issues:return {'status':'validation_failed','flags':issues,'verified':False}
    try:metrics=validate_extraction(value,bundle,source,cid)
    except ValueError as exc:
        label={'Unsupported literal':'unsupported_literal','Unknown or excluded source segment':'unknown_reference',
            'Event references unknown actor':'unknown_reference','Feature references unknown event':'unknown_reference',
            'Duplicate entity/feature ID':'duplicate_id'}.get(str(exc),'source_validation_error')
        return {'status':'validation_failed','flags':[{'label':label,'reason':str(exc)}],'verified':False}
    segments={s['segment_id']:s for s in bundle['segments']};feature_texts=[]
    source_compact,positions=compact_map(' '.join(s['text'] for s in bundle['segments']))
    for cue in ('laphuhop','truycuutrachnhiemhinhsu','hinhphatbosung','mienhinhphat'):
        if cue in source_compact:
            issues.append({'label':'possible_leakage','field':'/input/segments','cue':cue})
    for i,actor in enumerate(value['actors']):
        required={'accused':'bicao','victim':'bihai'}.get(actor['role'])
        if required and required not in source_compact:
            issues.append({'label':'legal_role_unconfirmed','field':f'/actors/{i}/role',
                'note':'No explicit role cue in supplied narrative; not a proof of wrong identity'})
    def numbers(text):
        return re.findall(r'\d+(?:[.,:/–-]\d+)*',text)
    for kind,rows in [('actors',value['actors']),('events',value['events'])]+[
            ('features/'+k,g) for k,g in value['features'].items()]:
        for i,row in enumerate(rows):
            field=f'/{kind}/{i}';support=' '.join(segments[s]['text'] for s in row['evidence_ids'])
            rendered=row.get('action_text',row.get('text',''))
            unsupported=sorted(set(numbers(rendered))-set(numbers(support)))
            if unsupported:issues.append({'label':'numeric_mismatch','field':field,'values':unsupported,
                'note':'Heuristic literal-number mismatch; not proven factual error'})
            if kind.startswith('features/'):
                feature_texts.append((re.sub(r'\W+','',row['text'].casefold()),field))
            c,_=compact_map(rendered)
            if any(cue in c for cue in ('tuyenphat','xuphatbicao','de nghihinhphat'.replace(' ',''))):
                issues.append({'label':'possible_leakage','field':field})
    seen={}
    for text,field in feature_texts:
        if text in seen:issues.append({'label':'duplicate_feature','field':field,'same_as':seen[text]})
        seen[text]=field
    # Coverage is a suspicion signal only: important source numbers absent from
    # all event/feature text are reported, without automatically rejecting them.
    rendered=' '.join(e['action_text'] for e in value['events'])+' '+ ' '.join(f['text'] for g in value['features'].values() for f in g)
    important=set(re.findall(r'\b\d+(?:[.,]\d+)+\s*(?:đồng|gam|gram|triệu|tỷ)',
                             ' '.join(s['text'] for s in bundle['segments']),re.I))
    missing=sorted(x for x in important if x not in rendered)
    if missing:issues.append({'label':'possible_omission','values':missing})
    for i,w in enumerate(value['warnings']):
        compact,_=compact_map(w)
        if any(cue in compact for cue in ('tentuongtu','trungten','khongdongnhat','bien theten'.replace(' ',''),'khongxacdinhduocchuthe')):
            issues.append({'label':'identity_ambiguity','field':f'/warnings/{i}'})
    if not value['events'] or not feature_texts:issues.append({'label':'empty_extraction'})
    return {'status':'validation_failed' if any(f['label']=='empty_extraction' for f in issues) else 'technical_pass','flags':issues,'verified':False,
            'semantic_status':'not_independently_verified','metrics':{k:v for k,v in metrics.items() if k!='pending'},
            'source_review':metrics['pending']}
