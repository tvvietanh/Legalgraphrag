"""Prepare an offline, source-pinned first-ten extraction review; never approve data."""
import argparse
from collections import Counter
import hashlib
import html
import json
from pathlib import Path
import sys

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / 'src'))
from vnlegal.extraction_batch import quality


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inside(root, value):
    path = (root / value).resolve()
    path.relative_to(root)
    return path


def dump(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def load_case(root, row):
    folder = inside(root, row['artifact_dir'])
    output = folder / 'output.json'
    value = read(output)
    run = folder.parent.parent
    mapping_path = run / 'input-cohort/inputs' / row['case_id'].replace(':', '-') / 'source-map.json'
    mapping = read(mapping_path)
    source_path = inside(root, mapping['source']['uri'])
    if sha(output) != row['output_sha256'] or sha(source_path) != row['source_sha256']:
        raise ValueError('Changed audit input: ' + row['case_id'])
    source = source_path.read_text(encoding='utf-8')
    if sha(source_path) != mapping['source']['sha256']:
        raise ValueError('Source-map hash mismatch')
    passage = mapping['passage']
    if source[passage['source_start']:passage['source_end']] != passage['text']:
        raise ValueError('Passage does not match source')
    result = quality(value, mapping['bundle'], source, row['case_id'])
    if result['status'] != row['revalidated_status']:
        raise ValueError('Changed validation result')
    if sorted({f['label'] for f in result['flags']}) != row['flags']:
        raise ValueError('Changed validation flags')
    return dict(row=row, output=value, mapping=mapping, source=source, quality=result,
                mapping_path=mapping_path, output_path=output, source_path=source_path)


def choose(rows, root):
    clean = [r for r in rows if r.get('revalidated_status') == 'technical_pass' and not r['flags']]
    # Deterministic purposive selection, not a random accuracy-estimation sample.
    loaded = [load_case(root, r) for r in clean]
    def complexity(c):
        d=c['output']
        return (len(d['events']) + sum(len(v) for v in d['features'].values()), d['case_id'])
    rules = [
        ('Một chủ thể được trích; kiểm độ đầy đủ và vai trò', lambda d: len(d['actors']) == 1),
        ('Nhiều chủ thể; kiểm nhầm người và liên kết hành vi', lambda d: len(d['actors']) >= 6),
        ('Có đủ bốn nhóm đặc trưng; kiểm nội dung từng nhóm', lambda d: all(d['features'].values())),
        ('Trống defendant_info; kiểm nguồn thiếu hay model bỏ sót', lambda d: not d['features']['defendant_info']),
        ('Trống criminal_acts; kiểm loại tài liệu và phạm vi', lambda d: not d['features']['criminal_acts']),
        ('Chuỗi nhiều sự kiện; kiểm thứ tự và liên kết đặc trưng', lambda d: len(d['events']) >= 8),
    ]
    picked, used = [], set()
    for reason, predicate in rules:
        candidates = [c for c in loaded if c['output']['case_id'] not in used and predicate(c['output'])]
        if not candidates:
            raise ValueError('No distinct case for sample stratum: '+reason)
        case = min(candidates, key=complexity)
        case.update(cohort='no_heuristic_flags', selection_reason=reason)
        picked.append(case); used.add(case['output']['case_id'])
    for flag, reason in [
        ('identity_ambiguity', 'Cờ danh tính; kiểm có gộp nhầm chủ thể không'),
        ('numeric_mismatch', 'Cờ con số; kiểm số liệu và ngữ cảnh dẫn chứng'),
        ('possible_omission', 'Cờ thiếu tình tiết; so toàn đoạn nguồn với trích xuất'),
        ('possible_leakage', 'Cờ rò rỉ nhãn; kiểm ranh giới facts và nội dung quyết định'),
    ]:
        candidates = [r for r in rows if r.get('revalidated_status') == 'technical_pass'
                      and flag in r.get('flags', []) and r['case_id'] not in used]
        # Minimum ID gives a stable choice independent of filesystem order.
        case = load_case(root, min(candidates, key=lambda r:r['case_id']))
        case.update(cohort='flagged_technical_pass', selection_reason=reason)
        picked.append(case); used.add(case['output']['case_id'])
    return picked


def review_items(case):
    d=case['output']; actors={a['actor_id']:a['mention_as_written'] for a in d['actors']}
    items=[]
    for a in d['actors']:
        items.append(dict(key='actor/'+a['actor_id'], title='Chủ thể '+a['actor_id'],
            value=a, evidence_ids=a['evidence_ids'], question='Tên/vai trò có đúng nguồn? Có gộp nhầm người không?'))
    for e in d['events']:
        items.append(dict(key='event/'+e['event_id'], title='Sự kiện '+e['event_id'], value=e,
            actor_names={i:actors[i] for i in e['actor_ids']}, evidence_ids=e['evidence_ids'],
            question='Ai làm gì? Liên kết actor_ids, trình tự, số liệu và thời điểm có đúng không?'))
    for dimension, features in d['features'].items():
        for f in features:
            items.append(dict(key='feature/'+f['feature_id'], title=dimension+' / '+f['feature_id'],
                value=f, evidence_ids=f['evidence_ids'],
                question='Nguồn có hỗ trợ ý nghĩa này và event_ids? Có suy diễn ý định hoặc nhầm người không?'))
    for key, title, question in [
        ('coverage', 'Độ đầy đủ và nhóm đặc trưng trống', 'Có bỏ sót người, hành vi, tài sản hoặc tình tiết quan trọng? Nhóm trống có hợp lý không?'),
        ('source-role', 'Tính chất thông tin', 'Có nhầm lời khai/cáo buộc với nhận định của tòa? Vai trò accused có nguồn xác nhận không?'),
        ('leakage-domain', 'Phạm vi và rò rỉ nhãn', 'Đây là bản án nội dung hay quyết định tố tụng? Facts có lẫn tội danh/hình phạt/kết luận không?'),
        ('unknowns-warnings', 'Điều chưa rõ và cảnh báo', 'unknowns/warnings có phù hợp? Thiếu thông tin có bị biến thành một khẳng định không?'),
        ('overall', 'Đánh giá hồ sơ', 'Phù hợp thử graph, cần sửa hay chưa đủ căn cứ? Nêu lỗi chính và cách sửa; không xác nhận hiệu lực luật ở bước này.'),
    ]:
        items.append(dict(key='case/'+key, title=title, value=dict(
            unknowns=d['unknowns'], warnings=d['warnings'],
            empty_dimensions=[k for k,v in d['features'].items() if not v]) if key=='unknowns-warnings' else {},
            evidence_ids=[], question=question))
    return items


CSS = '''body{font:16px/1.55 system-ui,sans-serif;margin:auto;max-width:1450px;padding:24px;color:#192b37;background:#f6f8fa}
h1,h2,h3{line-height:1.25}nav,header,.case{background:white;padding:22px;margin-bottom:24px;border:1px solid #d4dde2;border-radius:10px}
a{color:#075f92}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.5 ui-monospace,monospace;background:#f1f4f6;padding:12px}
table{width:100%;border-collapse:collapse}td,th{vertical-align:top;text-align:left;border:1px solid #ccd6dc;padding:12px}th{background:#edf3f7}
td:first-child{width:43%}select,textarea,input{box-sizing:border-box;max-width:100%;padding:8px;font:inherit}textarea{width:100%;min-height:72px}
.review{margin-top:12px;padding:12px;background:#fff8e5}.tag{font-size:14px;color:#596675}button{font:inherit;padding:10px 14px;cursor:pointer}
.sticky{position:sticky;top:0;background:#fff;padding:10px;border-bottom:1px solid #ccd6dc;z-index:2}.notice{border-left:4px solid #b77b00;padding-left:12px}
@media(max-width:800px){body{padding:10px}table,tbody,tr,td{display:block}thead{display:none}td:first-child{width:auto}.sticky{position:static}}
@media print{.sticky,button{display:none}.case{break-before:page}details{display:block}body{background:white}select,textarea{border:1px solid #aaa}}
'''


def render(cases, manifest, target):
    esc=lambda s:html.escape(str(s), quote=True)
    pretty=lambda v:esc(json.dumps(v,ensure_ascii=False,indent=2))
    content=['<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>Review Fact — 10 hồ sơ</title><style>'+CSS+'</style>',
        '<div class="sticky"><button id="export">Xuất kết quả review JSON</button> <span id="progress"></span></div>',
        '<header><h1>Review Fact — 10 hồ sơ đầu tiên</h1><p>6 hồ sơ không có cờ + 4 hồ sơ có cờ; mẫu có chủ đích, không dùng ước lượng độ chính xác toàn tập.</p>',
        '<p class="notice">Đây là nội dung do model trích xuất, chưa xác minh. Chọn Đúng / Cần sửa / Chưa đủ căn cứ cho từng mục. Nếu sửa hoặc chưa đủ căn cứ, ghi lý do và đoạn hỗ trợ. Không đánh đồng “không có cờ” với “đúng pháp lý”.</p>',
        '<p>Đọc nguồn → kiểm chủ thể → sự kiện → đặc trưng → kiểm độ đầy đủ/nhãn → kết luận từng hồ sơ. Các cạnh graph được kiểm qua actor_ids/event_ids đi kèm từng mục.</p>',
        '<p>File chạy offline. Dùng nút xuất JSON để lưu tiến độ, kể cả khi chưa xong; trình duyệt chỉ giữ trạng thái trong trang đang mở, đóng trang có thể mất. Có thể dùng review.md để ghi lâu dài.</p>',
        '<label>Người review: <input id="reviewer" placeholder="Tên hoặc mã reviewer"></label></header><nav><h2>Danh sách hồ sơ</h2><ol>']
    for i,c in enumerate(cases,1):
        content.append('<li><a href="#case-'+str(i)+'">'+esc(c['output']['case_id'])+'</a> — '+esc(c['selection_reason'])+'</li>')
    content.append('</ol></nav>')
    for i,c in enumerate(cases,1):
        d=c['output']; m=c['mapping']; segments={s['segment_id']:s for s in m['bundle']['segments']}
        content.append('<section class="case" id="case-'+str(i)+'"><h2>'+str(i)+'. '+esc(d['case_id'])+'</h2><p>'+esc(c['selection_reason'])+'</p>')
        content.append('<p class="tag">Nhóm: '+esc(c['cohort'])+' · Cờ: '+esc(', '.join(c['row']['flags']) or 'không có')+'</p>')
        content.append('<details><summary>Metadata, nguồn và SHA256</summary><pre>'+pretty(dict(source=m['source'],
            output_path=str(c['output_path']), source_map=str(c['mapping_path']),
            source_start=m['passage']['source_start'], source_end=m['passage']['source_end']))+'</pre></details>')
        content.append('<details open><summary>Đoạn nguồn trước khi lọc (đối chiếu độ đầy đủ)</summary><pre>'+esc(m['passage']['text'])+'</pre></details>')
        content.append('<details><summary>Các đoạn nguồn thực tế được cấp cho model và chi tiết cờ</summary>')
        for s in segments.values():
            content.append('<p><b>'+esc(s['segment_id'])+'</b> ['+str(s['start'])+', '+str(s['end'])+')</p><pre>'+esc(s['text'])+'</pre>')
        content.append('<pre>'+pretty(dict(flags=c['quality']['flags'], excluded=m['bundle'].get('excluded'),
            leakage_freedom_verified=m.get('leakage_freedom_verified')))+'</pre></details>')
        content.append('<details><summary>Toàn văn TXT nguồn — chỉ để đối chiếu, không phải toàn bộ input model</summary><pre>'+esc(c['source'])+'</pre></details>')
        content.append('<table><thead><tr><th>Trích xuất / quan hệ cần kiểm</th><th>Dẫn chứng nguyên văn và đánh giá</th></tr></thead><tbody>')
        for item in c['items']:
            key=d['case_id']+'|'+item['key']
            content.append('<tr><td><h3>'+esc(item['title'])+'</h3><p>'+esc(item['question'])+'</p><pre>'+pretty(item['value'])+'</pre>')
            if item.get('actor_names'): content.append('<pre>'+pretty(item['actor_names'])+'</pre>')
            content.append('</td><td>')
            for sid in item['evidence_ids']:
                s=segments[sid]
                content.append('<b>'+esc(sid)+' ['+str(s['start'])+', '+str(s['end'])+')</b><pre>'+esc(s['text'])+'</pre>')
            if not item['evidence_ids']:
                content.append('<p>Đối chiếu đoạn nguồn và các mục bên trên; đây là câu hỏi review toàn hồ sơ.</p>')
            content.append('<div class="review"><select data-key="'+esc(key)+'"><option value="pending">Chưa review</option><option value="correct">Đúng</option><option value="needs_correction">Cần sửa</option><option value="insufficient_basis">Chưa đủ căn cứ</option></select><textarea data-note="'+esc(key)+'" placeholder="Lý do, nội dung sửa, segment ID / offset hỗ trợ"></textarea></div></td></tr>')
        content.append('</tbody></table><p><a href="#">Về đầu trang</a></p></section>')
    initial=json.dumps(dict(schema_version='vnlegal.fact-review.v1',bundle_id=manifest['bundle_id'],
        selection_sha256=manifest['selection_sha256'], reviewer='', status='in_progress', legally_verified=False,
        cases=[dict(case_id=c['output']['case_id'],output_sha256=sha(c['output_path']),
            source_sha256=sha(c['source_path']),decisions=[dict(item_id=t['key'],decision='pending',note='') for t in c['items']]) for c in cases]),ensure_ascii=False).replace('<','\\u003c')
    content.append('<script>const template='+initial+''';
const selects=[...document.querySelectorAll('select[data-key]')];
function progress(){document.querySelector('#progress').textContent=selects.filter(s=>s.value!=='pending').length+' / '+selects.length+' mục đã đánh dấu';}
selects.forEach(s=>s.addEventListener('change',progress));progress();
document.querySelector('#export').addEventListener('click',()=>{
 const result=JSON.parse(JSON.stringify(template));result.reviewer=document.querySelector('#reviewer').value;result.exported_at=new Date().toISOString();
 const notes=new Map([...document.querySelectorAll('textarea[data-note]')].map(e=>[e.dataset.note,e.value]));
 const choices=new Map(selects.map(e=>[e.dataset.key,e.value]));
 result.cases.forEach(c=>c.decisions.forEach(d=>{const key=c.case_id+'|'+d.item_id;d.decision=choices.get(key);d.note=notes.get(key);}));
 result.status=selects.every(s=>s.value!=='pending')?'submitted_for_review':'in_progress';
 const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));
 const link=document.createElement('a');link.href=url;link.download='fact-review-first10-results.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
});</script></html>''')
    target.write_text('\n'.join(content),encoding='utf-8')
    return json.loads(initial)


def prepare(root, inventory_path, out):
    if out.exists(): raise FileExistsError('Choose a new review output; preserve previous reviews')
    cases=choose(read(inventory_path),root)
    for c in cases: c['items']=review_items(c)
    selection=[dict(case_id=c['output']['case_id'],cohort=c['cohort'],reason=c['selection_reason'],flags=c['row']['flags'],
        output_path=str(c['output_path'].relative_to(root)),output_sha256=sha(c['output_path']),
        source_map_path=str(c['mapping_path'].relative_to(root)),source_map_sha256=sha(c['mapping_path']),
        source_path=str(c['source_path'].relative_to(root)),source_sha256=sha(c['source_path']),items=len(c['items'])) for c in cases]
    selection_hash=hashlib.sha256(json.dumps(selection,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    manifest=dict(bundle_id='fact-review-first10-v001',status='awaiting_human_review',verified=False,
        cases=10, cohorts=dict(Counter(c['cohort'] for c in cases)),selection_method='deterministic_purposive',
        selection_sha256=selection_hash,inventory_sha256=sha(inventory_path),code_sha256=sha(Path(__file__)),
        source_validation_passed=True,api_called=False,selection=selection)
    out.mkdir(parents=True)
    template=render(cases,manifest,out/'index.html')
    dump(out/'review-template.json',template)
    dump(out/'selection.json',selection)
    md=['# Review 10 hồ sơ — bản ghi thủ công','',
        'Mọi mục đang chờ review. Điền Đúng / Cần sửa / Chưa đủ căn cứ, kèm lý do và dẫn chứng. Không tự sửa output gốc.',
        'Mở index.html để xem từng trích xuất cạnh nguồn. Item ID ở đây khớp review-template.json.','']
    for c in cases:
        md.extend(['## '+c['output']['case_id'],'',c['selection_reason'],'','| Item ID | Mục | Đánh giá | Lý do / sửa / nguồn |','| --- | --- | --- | --- |'])
        for item in c['items']: md.append('| '+item['key']+' | '+item['title']+' | Chưa review | |')
        md.append('')
    (out/'review.md').write_text('\n'.join(md),encoding='utf-8')
    (out/'README.md').write_text('''# Bộ review Fact đầu tiên — 10 hồ sơ

Mở **index.html** bằng trình duyệt. Sáu hồ sơ không có cờ và bốn hồ sơ có cờ
được chọn có chủ đích để thử tiêu chí; không đại diện thống kê toàn corpus.

1. Đọc nguồn, kiểm chủ thể, sự kiện, bốn nhóm đặc trưng và các liên kết.
2. Đánh dấu từng mục: Đúng / Cần sửa / Chưa đủ căn cứ. Ghi lý do và segment ID.
3. Kiểm riêng độ đầy đủ, tính chất lời khai/nhận định, phạm vi và rò rỉ nhãn.
4. Bấm Xuất kết quả review JSON để lưu xuống máy, kể cả chưa xong. Trang không
   tự lưu sau khi đóng; bản HTML chưa hỗ trợ nhập lại JSON. Muốn sửa nhiều lượt,
   dùng review.md hoặc review-template.json và lưu file bằng editor.

selection.json/manifest.json pin lựa chọn và SHA256 nguồn/response/source-map.
review-template.json để trống mọi quyết định. Không chỉnh response, graph hoặc
verified từ việc mở bundle. Không có API, máy chủ hay tài nguyên ngoài trang.

Cờ validator chỉ gợi ý vị trí cần xem, không phải kết luận. Kiểm từ thông tin
được cấp cho model trước; toàn văn TXT bổ sung ngữ cảnh nhưng không được coi
là bằng chứng model đã nhìn thấy. Nhóm trống có thể hợp lý nếu nguồn không nói.

Phạm vi lượt này là tình tiết/quan hệ. Review nhãn kết tội, luật, hiệu lực và
checklist sẽ làm riêng; duyệt bộ mẫu không xác minh cả corpus.
''',encoding='utf-8')
    manifest['files']={name:sha(out/name) for name in ['index.html','review.md','review-template.json','selection.json','README.md']}
    dump(out/'manifest.json',manifest)
    print(json.dumps(dict(output=str(out.relative_to(root)),cases=len(cases),cohorts=manifest['cohorts'],
        review_items=sum(len(c['items']) for c in cases),status=manifest['status']),ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--inventory',default='data/runs/graph-readiness-v001/inventory.json')
    parser.add_argument('--output',default='data/review/fact-review-first10-v001')
    args=parser.parse_args();root=args.workspace.resolve()
    prepare(root,inside(root,args.inventory),inside(root,args.output))
