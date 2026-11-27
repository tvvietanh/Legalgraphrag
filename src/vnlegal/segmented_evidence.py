"""Select short source segments by ID; compute exact offsets in Python."""
from collections import defaultdict
from copy import deepcopy
import hashlib
import re
from jsonschema import Draft202012Validator
from .enrichment_validation import validate_enrichment


def schema_for_case(template, case_id):
    """Bind a pilot schema to the new input identity without changing old artifacts."""
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError('Expected nonempty case ID')
    result = deepcopy(template)
    result['properties']['case_id'] = {'const': case_id}
    Draft202012Validator.check_schema(result)
    return result


def segment_passage(passage, source, max_characters=240):
    if type(max_characters) is not int or not 40<=max_characters<=400:
        raise ValueError('Segment size must be between 40 and 400 Unicode characters')
    a,b=passage['source_start'],passage['source_end']
    if (type(a) is not int or type(b) is not int or not 0<=a<b<=len(source)
            or source[a:b]!=passage['text']):
        raise ValueError('Stale or invalid source passage')
    segments=[]
    boundaries=[a]+[a+m.end() for m in re.finditer(r'(?<=[.!?;])\s+|\n+',source[a:b])]+[b]
    for left,right in zip(boundaries,boundaries[1:]):
        while left<right and source[left].isspace():left+=1
        while right>left and source[right-1].isspace():right-=1
        while left<right:
            end=min(left+max_characters,right)
            if end<right:
                whitespace=[m.start()+left for m in re.finditer(r'\s+',source[left:end])]
                if whitespace:end=whitespace[-1]
            trimmed=end
            while trimmed>left and source[trimmed-1].isspace():trimmed-=1
            segments.append({'segment_id':'s'+str(len(segments)+1).zfill(4),
                'start':left,'end':trimmed,'text':source[left:trimmed]})
            left=end
            while left<right and source[left].isspace():left+=1
    if not segments:raise ValueError('Empty passage')
    return {'source_sha256':hashlib.sha256(source.encode()).hexdigest(),
            'passage_sha256':hashlib.sha256(source[a:b].encode()).hexdigest(),
            'source_start':a,'source_end':b,'max_characters':max_characters,'segments':segments}


def wire_schema(schema):
    result=deepcopy(schema)
    ids={'type':'array','items':{'type':'string'},'minItems':1,'maxItems':3,'uniqueItems':True}
    if 'features' in result['properties']:
        for spec in result['properties']['features']['properties'].values():
            spec['items']={'type':'object','properties':{'text':spec['items'],'segment_ids':deepcopy(ids)},
                           'required':['text','segment_ids'],'additionalProperties':False}
        result['properties'].pop('evidence')
        result['required'].remove('evidence')
        return result
    evidence=result['properties']['evidence']['items']
    evidence['properties'].pop('start');evidence['properties'].pop('end')
    evidence['properties']['segment_ids']=ids
    evidence['required']=[key for key in evidence['required'] if key not in ('start','end')]+['segment_ids']
    return result


def materialize(value,kind,schema,passage,source,bundle):
    expected=segment_passage(passage,source,bundle['max_characters'])
    if expected!=bundle:raise ValueError('Stale segment map')
    Draft202012Validator(wire_schema(schema)).validate(value)
    value=deepcopy(value)
    if kind=='features':
        rows=[]
        for dimension,items in value['features'].items():
            for index,item in enumerate(items):
                rows.append({'dimension':dimension,'index':index,'segment_ids':item['segment_ids']})
            value['features'][dimension]=[item['text'] for item in items]
        value['evidence']=rows
    key='dimension' if kind=='features' else 'collection'
    segments=bundle['segments'];indices={row['segment_id']:i for i,row in enumerate(segments)}
    selected=defaultdict(set)
    for row in value['evidence']:
        identity=(row[key],row['index'])
        for sid in row['segment_ids']:
            if sid not in indices:raise ValueError('Unknown segment ID')
            if indices[sid] in selected[identity]:raise ValueError('Duplicate segment support')
            selected[identity].add(indices[sid])
        if len(selected[identity])>3:raise ValueError('Evidence item selects too many segments')
    result=deepcopy(value);result['evidence']=[]
    for (name,index),chosen in selected.items():
        if len(segments)>3 and len(chosen)==len(segments):raise ValueError('Whole-passage evidence is not allowed')
        groups=[]
        for i in sorted(chosen):
            if groups and i==groups[-1][-1]+1:groups[-1].append(i)
            else:groups.append([i])
        for group in groups:
            result['evidence'].append({key:name,'index':index,
                'start':segments[group[0]]['start'],'end':segments[group[-1]]['end']})
    checks=validate_enrichment(result,kind,schema,passage,source)
    return result,checks
