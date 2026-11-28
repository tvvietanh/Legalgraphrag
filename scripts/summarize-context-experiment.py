"""Produce local source-linked paired review; never invent semantic gold scores."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys
from jsonschema import Draft202012Validator
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.context_experiment import extraction_schema


def diagnostics(value,context,case_id):
    if not isinstance(value,dict):return [{'field':'/','problem':'no_readable_extraction'}]
    errors=[]
    for error in Draft202012Validator(extraction_schema(case_id)).iter_errors(value):
        field='/'+ '/'.join(map(str,error.absolute_path))
        if error.validator=='required' and isinstance(error.instance,dict):
            for key in set(error.validator_value)-set(error.instance):
                errors.append({'field':field+'/'+key,'problem':'schema_required'})
        else:errors.append({'field':field,'problem':'schema_'+str(error.validator)})
    if errors:return errors
    segments={s['segment_id']:s for s in context['segments']}
    for group in ['actors','events']:
        for i,item in enumerate(value[group]):
            selected=[segments[s] for s in item['evidence_ids'] if s in segments]
            for key in ['mention_as_written','object_as_written','time_as_written']:
                if key in item and not any(item[key] in s['text'] for s in selected):
                    errors.append({'field':f'/{group}/{i}/{key}','problem':'literal_not_exact_in_selected_source',
                        'source_segments':item['evidence_ids']})
    return errors


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);a=p.parse_args();run=a.run.resolve()
    report=json.loads((run/'summary.json').read_text());mapping={};table=[];human=[];pending=[]
    for case in report['cases']:
        cid=case['case_id'];folder=run/cid.replace(':','-')
        context=json.loads((folder/'context-map.json').read_text())
        flip=int(hashlib.sha256(('blind-context-v001:'+cid).encode()).hexdigest(),16)%2
        labels=dict(zip(['X','Y'],['AB','C'] if not flip else ['C','AB']))
        mapping[cid]=labels
        lines=['# Review '+cid,'','Đánh giá theo nguồn được cung cấp; đây không phải gold hoặc benchmark.',
               'X/Y ẩn tên phương án để giảm định kiến; không phải thử nghiệm double-blind.',
               'Không mở blind-mapping.json hoặc bảng chi phí trước khi chấm nếu muốn giữ tên ẩn.',
               '', '## Nguồn được phép dùng','']
        for segment in context['segments']:
            lines+=['- '+segment['segment_id']+': '+segment['text'].replace('\n',' ') ]
        lines+=['', 'Đoạn bị loại: '+str(len(context['excluded']))+'. Xem context-map.json để review bộ lọc riêng; không tính nội dung bị loại là lỗi bỏ sót của mô hình.','']
        for label,variant in labels.items():
            filename='ab.response.json' if variant=='AB' else 'c.response.json'
            path=folder/filename;value=json.loads(path.read_text()) if path.exists() else None
            if variant=='C' and isinstance(value,dict):value=value.get('revision')
            issues=diagnostics(value,context,cid)
            for index,issue in enumerate(issues):
                pending.append({'review_id':f'context-v001-{cid.replace(":","-")}-{variant}-qc-{index:03}',
                    'subject_id':cid,'variant':variant,'status':'needs_review',**issue})
            (folder/(variant.lower()+'.qc-details.json')).write_text(json.dumps(issues,ensure_ascii=False,indent=2)+'\n')
            lines+=['## Phương án '+label,'']
            if not isinstance(value,dict) or 'features' not in value:
                lines+=['Không có extraction JSON sử dụng được để review. Giữ là lỗi định dạng, không dựng lại bằng tay.','']
            else:
                for group in ['actors','events']:
                    lines+=['### '+('Người tham gia' if group=='actors' else 'Sự kiện'),'']
                    for row in value.get(group,[]):lines.append('- '+json.dumps(row,ensure_ascii=False))
                    lines.append('')
                lines+=['### Đặc trưng','']
                for group,items in value.get('features',{}).items():
                    lines.append('**'+group+'**')
                    for item in items:
                        lines.append('- '+item.get('feature_id','?')+': '+item.get('text','')+' — nguồn '+', '.join(item.get('evidence_ids',[])))
                lines+=['','Chưa rõ: '+json.dumps(value.get('unknowns',[]),ensure_ascii=False),
                        'Cảnh báo: '+json.dumps(value.get('warnings',[]),ensure_ascii=False),'']
            human.append({'review_id':cid.replace(':','-')+'-'+label,'case_id':cid,'label':label,
                **{key:'' for key in ['completeness','relevance','supported_meaning','nonduplication','actor_event_relations','evidence_precision','notes']}})
        lines+=['## Rubric 1–5','',
            '- Đầy đủ: bao quát các ý quan trọng trong nguồn cho phép; không thưởng đơn thuần vì thêm nhiều item.',
            '- Liên quan: giữ thông tin giúp phân biệt vụ án, giảm chi tiết vụn hoặc boilerplate.',
            '- Có căn cứ: ý không mạnh hơn dẫn chứng, không biến chưa biết thành phủ định hoặc kết luận pháp lý.',
            '- Không lặp: gộp ý trùng nhưng giữ hành vi khác nhau.',
            '- Quan hệ: đúng người/hành vi/đối tượng, không nhập người trùng tên.',
            '- Dẫn chứng: đúng ý, đủ hẹp, nguồn kiểm được.',
            '1=nhiều lỗi quan trọng, 3=còn lỗi cần sửa, 5=không thấy lỗi đáng kể trong mẫu; ghi lý do và ID đoạn.',
            'Các điểm để trống cho người review. Không gán điểm từ số item hoặc một LLM tự chấm.']
        (folder/'blind-review.md').write_text('\n'.join(lines)+'\n')
        for variant,qc in case['variants'].items():
            usage=qc.get('request',{}).get('usage',[])
            table.append({'case_id':cid,'variant':variant,'technical_status':qc['status'],
                'actor_count':qc.get('actor_count'),'event_count':qc.get('event_count'),
                'feature_count':qc.get('feature_count'),'exact_duplicate_features':qc.get('exact_normalized_duplicate_features'),
                'distinct_spans':qc.get('distinct_support_spans'),
                'reported_tokens':sum(u['total_tokens'] for u in usage),
                'seconds':qc.get('request',{}).get('seconds'),
                'changes_reported':qc.get('changes_reported')})
    with (run/'blind-mapping.json').open('w') as f:json.dump(mapping,f,indent=2)
    if table:
        with (run/'metrics.csv').open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(table[0]));writer.writeheader();writer.writerows(table)
    if human and not (run/'human-review.csv').exists():
        with (run/'human-review.csv').open('x',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(human[0]));writer.writeheader();writer.writerows(human)
    (run/'pending-review.jsonl').write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in pending))
    by_variant={}
    for variant in ['AB','C']:
        rows=[r for r in table if r['variant']==variant]
        by_variant[variant]={'attempted_cases':len(rows),'technical_passes':sum(r['technical_status']=='technical_checks_passed' for r in rows),
            'reported_tokens':sum(r['reported_tokens'] for r in rows),'seconds':round(sum(r['seconds'] or 0 for r in rows),3)}
    result={'experiment_status':report['status'],'cases_recorded':len(report['cases']),
        'variants':by_variant,'post_attempts':report['post_attempts'],
        'semantic_winner':'not_determined_without_source_review','verified':False,
        'human_scores_filled':False,'critic_cost_is_additional_to_AB':True}
    (run/'comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    lines=['# Bắt đầu review A+B và C','',
        'C là A+B cộng thêm bước phản biện, nên chi phí hoàn chỉnh C gồm cả AB và request C.',
        'Chưa có gold hoặc điểm người dùng: không chọn phương án thắng từ số item/QC đơn thuần.','',
        '1. Mở blind-review.md của từng hồ sơ dưới đây.',
        '2. Ghi điểm và ID nguồn giải thích vào human-review.csv.',
        '3. Sau review mới mở blind-mapping.json, metrics.csv và comparison.json.','']
    for case in report['cases']:
        name=case['case_id'].replace(':','-');lines.append('- ['+case['case_id']+']('+name+'/blind-review.md)')
    lines+=['','File input/response thật và context-map nằm trong từng thư mục hồ sơ. selection.json ghi khung chọn mẫu và đoạn nguồn, summary.json ghi usage/checkpoint.',
            'Status thí nghiệm: '+report['status']+'. Tất cả output là candidate; không bật lịch tự động từ kết quả này.']
    (run/'review.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
