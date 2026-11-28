"""Equivalent prompt serialization and strict JSON/record-text parsers."""
import json
import re
from .agents.remote_model import strict_json
from .context_experiment import DIMENSIONS

CONTRACT='''case_id:string. actors:[{actor_id,mention_as_written,role,evidence_ids}].
events:[{event_id,actor_ids,action_text,sequence,evidence_ids,object_as_written?,time_as_written?}].
features:{defendant_info:[],criminal_acts:[],victim_property_details:[],intent_remorse:[]};
mỗi phần tử features là {feature_id,text,event_ids,evidence_ids}.
unknowns:[{field,reason}]; warnings:[string]. Trường có ? được bỏ nếu không rõ.
role chỉ accused/victim/other/unclear. ID là string, sequence là integer>=1.
Tối đa12actor,16event,8feature mỗi nhóm. Mỗi evidence_ids có1..3 ID, không lặp.
actor_ids chỉ người thực hiện hành động, không tự thêm chủ sở hữu nếu không hành động.
as_written phải giữ nguyên cả spacing và lỗi chữ của nguồn trong một segment đã chọn.
Không sửa OCR ở trường nguyên văn. action_text/text được diễn đạt lại nhưng không thêm ý.
time_as_written chỉ ngày/giờ nguyên văn, không chép nguyên câu sự kiện.
Không thêm tội danh/kết luận luật, không suy người có tên giống nhau là một.'''

JSON_RULE='Trả duy nhất một JSON object đúng các trường ở hợp đồng, không Markdown hoặc giải thích ngoài JSON.'
TEXT_RULE='''Trả text record, KHÔNG Markdown/JSON. Mỗi record một dòng, các cột cách nhau bằng TAB thật.
Trong giá trị, escape backslash thành \\\\, TAB thành \\t, xuống dòng thành \\n.
Không dùng dấu nháy để bao field. ID list ngăn bằng dấu phẩy, list rỗng để trống.
CASE<TAB>case_id
ACTOR<TAB>actor_id<TAB>mention_as_written<TAB>role<TAB>evidence_ids
EVENT<TAB>event_id<TAB>actor_ids<TAB>sequence<TAB>action_text<TAB>object_as_written hoặc rỗng<TAB>time_as_written hoặc rỗng<TAB>evidence_ids
FEATURE<TAB>nhóm trong4nhóm<TAB>feature_id<TAB>text<TAB>event_ids<TAB>evidence_ids
UNKNOWN<TAB>field<TAB>reason
WARNING<TAB>text
Kết thúc bằng một dòng END. Viết TAB thật thay ký hiệu <TAB>.'''


def material(case_id,segments,rules,input_format,output_format):
    source=[{'id':s['segment_id'],'p':s['paragraph_id'],'prev':s['previous_id'],
             'next':s['next_id'],'text':s['text']} for s in segments]
    fields={'task_rules':rules,'case_id':case_id,'segments':source,
            'output_contract':CONTRACT,'output_format':JSON_RULE if output_format=='json' else TEXT_RULE}
    if input_format=='json':return json.dumps(fields,ensure_ascii=False,separators=(',',':'))
    if input_format!='text':raise ValueError('Unsupported input format')
    lines=['TASK',rules,'CASE',case_id,'SEGMENTS (id | paragraph | previous | next | text)']
    for s in source:
        # JSON-encode only text cells to disambiguate embedded newline or delimiter.
        lines.append(f"[{s['id']};{s['p']};prev={s['prev'] or '-'};next={s['next'] or '-'}] "+s['text'])
    lines+=['OUTPUT CONTRACT',CONTRACT,'OUTPUT FORMAT',fields['output_format']]
    return '\n'.join(lines)


def unescape(cell):
    result=[];i=0;codes={'n':'\n','r':'\r','t':'\t','\\':'\\'}
    while i<len(cell):
        if cell[i]!='\\':result.append(cell[i]);i+=1;continue
        if i+1>=len(cell) or cell[i+1] not in codes:raise ValueError('Invalid record escape')
        result.append(codes[cell[i+1]]);i+=2
    return ''.join(result)


def parse_records(raw):
    result={'case_id':None,'actors':[],'events':[],
            'features':{k:[] for k in DIMENSIONS},'unknowns':[],'warnings':[]}
    ended=False
    def ids(value):return value.split(',') if value else []
    for line in raw.splitlines():
        if not line.strip():continue
        if ended:raise ValueError('Data after END')
        if line=='END':ended=True;continue
        parts=[unescape(c) for c in line.split('\t')];kind=parts[0]
        if kind=='CASE' and len(parts)==2 and result['case_id'] is None:result['case_id']=parts[1]
        elif kind=='ACTOR' and len(parts)==5:
            result['actors'].append(dict(zip(['actor_id','mention_as_written','role','evidence_ids'],parts[1:4]+[ids(parts[4])])))
        elif kind=='EVENT' and len(parts)==8:
            if not re.fullmatch(r'[1-9]\d*',parts[3]):raise ValueError('Invalid event sequence')
            event={'event_id':parts[1],'actor_ids':ids(parts[2]),'sequence':int(parts[3]),
                   'action_text':parts[4],'evidence_ids':ids(parts[7])}
            if parts[5]:event['object_as_written']=parts[5]
            if parts[6]:event['time_as_written']=parts[6]
            result['events'].append(event)
        elif kind=='FEATURE' and len(parts)==6 and parts[1] in DIMENSIONS:
            result['features'][parts[1]].append({'feature_id':parts[2],'text':parts[3],
                                               'event_ids':ids(parts[4]),'evidence_ids':ids(parts[5])})
        elif kind=='UNKNOWN' and len(parts)==3:result['unknowns'].append({'field':parts[1],'reason':parts[2]})
        elif kind=='WARNING' and len(parts)==2:result['warnings'].append(parts[1])
        else:raise ValueError('Invalid record type or columns')
    if not ended or result['case_id'] is None:raise ValueError('Incomplete record response')
    return result


def parse(raw,output_format):
    return strict_json(raw) if output_format=='json' else parse_records(raw)


def recover_fence(raw):
    # Only remove a complete outer code fence, not alter response contents.
    text=raw.strip();lines=text.splitlines()
    if len(lines)>=3 and lines[0] in ('```','```json','```text','```tsv') and lines[-1]=='```':
        return '\n'.join(lines[1:-1]),'removed_outer_code_fence'
    return None,None
