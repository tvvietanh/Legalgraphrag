"""Audit saved benchmark artifacts and report statistics, without any inference.

Only saved JSON/JSONL, CSV and corpus spans are read. No model, embedding runtime,
benchmark runner, network client or automatic retry is imported or invoked.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import csv
import hashlib
import json
import math
from pathlib import Path
import shutil
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from vnlegal.research_metrics import semantic_metrics, summary
from vnlegal.rag.metrics import answer_scores, retrieval_scores
from vnlegal.rag.benchmark import normalized

VARIANTS = ['vector', 'naive-graph', 'legalgraphrag']
LABELS = {'vector': 'Vector RAG', 'naive-graph': 'Naive Graph RAG',
          'legalgraphrag': 'LegalGraphRAG Full (QA adapter)'}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def save(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def close(a, b):
    return a is None and b is None or isinstance(a, (int, float)) and isinstance(b, (int, float)) and math.isclose(a, b, abs_tol=1e-12)


def verify_entries(root, entries):
    failures = []
    for entry in entries:
        p = root / entry['path']
        if not p.is_file() or p.stat().st_size != entry['bytes'] or sha(p) != entry['sha256']:
            failures.append(entry['path'])
    if failures:
        raise ValueError('Integrity failures: ' + repr(failures))
    return {'files': len(entries), 'bytes': sum(e['bytes'] for e in entries), 'mismatches': []}


def metric_retrieval(question, context, sources):
    ranked = list(dict.fromkeys(c['source_id'] for c in context))
    if question['qrel_level'] == 'document':
        ranked = list(dict.fromkeys('document:' + normalized(sources[sid]['document_id'])
                      if sources[sid].get('document_id') else sid for sid in ranked))
    values = retrieval_scores(ranked, question['gold_source_ids'])
    values['all_gold_in_context'] = float(set(question['gold_source_ids']) <= set(ranked))
    return {question['qrel_level'] + '_' + key: value for key, value in values.items()}


def check_context(context, chunks, sources):
    for c in context:
        original = chunks[c['chunk_id']]
        assert all(c[k] == original[k] for k in ('source_id', 'start', 'end', 'text'))
        assert sources[c['source_id']]['text'][c['start']:c['end']] == c['text']


def csv_file(path, fields, rows):
    with Path(path).open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def pct(value):
    return 'N/A' if value is None else f'{100 * value:.2f}%'


def cell(system, key):
    d = system['metrics'].get(key, {})
    return f"{pct(d.get('mean'))} (n={d.get('n', 0)})"


def table(headers, rows):
    return '\n'.join(['| ' + ' | '.join(headers) + ' |',
                      '| ' + ' | '.join(['---'] * len(headers)) + ' |'] +
                     ['| ' + ' | '.join(map(str, row)) + ' |' for row in rows])


def journal_audit(folder):
    stats = {}; journal_rows = []
    for kind in ('model-calls', 'judge-calls'):
        counter = Counter(); roles = Counter(); unresolved = []
        for directory in sorted((folder / kind).iterdir()):
            if not directory.is_dir():
                continue
            req = read(directory / 'request.json'); body = req['body']
            assert body['model'] == 'qwen3:4b' and body['think'] is False
            assert body['options']['num_ctx'] == 16384 and body['options']['temperature'] == 0
            counter['requests'] += 1; roles[req['role']] += 1
            if kind == 'model-calls':
                payload = json.loads(body['messages'][1]['content'])
                assert set(payload) <= {'question', 'event_date', 'context', 'instruction'}
            raw_path = directory / 'raw.json'
            if not raw_path.exists():
                unresolved.append({'path': str(directory), 'state': 'uncertain_request_without_raw'})
                continue
            raw = read(raw_path); value = json.loads(raw['message']['content'])
            assert raw['done'] and raw['done_reason'] == 'stop'
            assert raw.get('prompt_eval_count', 0) + 128 >= req['input_tokens']
            counter['raw_responses'] += 1
            counter['prompt_tokens'] += raw.get('prompt_eval_count', 0)
            counter['output_tokens'] += raw.get('eval_count', 0)
            completed = directory / 'completed.json'
            if completed.exists():
                receipt = read(completed)
                assert receipt['raw_sha256'] == sha(raw_path) and receipt['value'] == value
                counter['completed_receipts'] += 1
            else:
                unresolved.append({'path': str(directory), 'state': 'raw_retained_without_validated_receipt',
                                   'role': req['role'], 'prompt_tokens': raw.get('prompt_eval_count', 0),
                                   'output_tokens': raw.get('eval_count', 0)})
            journal_rows.append({'phase': folder.name, 'kind': kind, 'journal_id': directory.name,
                                 'role': req['role'], 'validated': completed.exists(),
                                 'prompt_tokens': raw.get('prompt_eval_count', 0),
                                 'output_tokens': raw.get('eval_count', 0), 'raw_sha256': sha(raw_path)})
        stats[kind] = dict(counter, roles=dict(roles), unresolved=unresolved)
    return stats, journal_rows


def plot(out, report, retention):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    plt.rcParams.update({'font.size': 10, 'axes.spines.top': False, 'axes.spines.right': False})
    colors = ['#31688e', '#d59527', '#238b6b']
    labels = ['Vector RAG', 'Naive Graph RAG', 'LegalGraphRAG QA']
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.8), layout='constrained')
    keys = ['article_recall@5', 'document_recall@5', 'token_f1']
    names = ['Article Recall@5 (n=207)', 'Document Recall@5 (n=93)', 'Token F1 (n=300)']
    x = np.arange(3)
    for ax, key, name in zip(axes, keys, names):
        vals = [report['systems'][v]['metrics'][key]['mean'] for v in VARIANTS]
        bars = ax.bar(x, vals, color=colors)
        for b, value in zip(bars, vals):
            ax.annotate(f'{value:.3f}', (b.get_x() + b.get_width()/2, value), ha='center', va='bottom')
        ax.set_xticks(x, ['Vector', 'Naive Graph', 'LegalGraph QA'], rotation=15)
        ax.set_ylim(0, 1.05); ax.set_title(name); ax.grid(axis='y', alpha=.2); ax.set_axisbelow(True)
    fig.suptitle('Saved primary300 results: retrieval and lexical answer quality')
    for ext in ('png', 'svg'):fig.savefig(out / ('objective-comparison.' + ext), dpi=180)
    plt.close(fig)
    metrics = ['claim_correctness_f1', 'token_f1', 'faithfulness', 'article_recall@5', 'document_recall@5']
    names = ['Claim F1 (self-judge)', 'Token F1', 'Faithfulness (self-judge)', 'Article Recall@5', 'Document Recall@5']
    fig, ax = plt.subplots(figsize=(10, 5.5), layout='constrained')
    for j, (contrast, label, color) in enumerate([
        ('legalgraphrag_minus_vector', 'LegalGraph QA - Vector', colors[0]),
        ('legalgraphrag_minus_naive-graph', 'LegalGraph QA - Naive Graph', colors[1])]):
        for i, name in enumerate(metrics):
            d = report['paired_bootstrap_ci95']['all'][contrast][name]
            y = i + (j-.5)*.22; lo, hi = [100*a for a in d['ci95']]; mean = 100*d['mean']
            ax.plot([lo, hi], [y, y], color=color, linewidth=2)
            ax.scatter([mean], [y], color=color, label=label if i == 0 else None)
    ax.set_yticks(range(len(names)), names);ax.invert_yaxis();ax.axvline(0, color='#666', linewidth=1)
    ax.set_xlabel('Paired difference, percentage points; unadjusted 95% bootstrap CI')
    ax.set_title('Positive favors LegalGraph QA for these higher-is-better metrics')
    ax.legend(loc='best');ax.grid(axis='x', alpha=.2)
    for ext in ('png','svg'):fig.savefig(out / ('paired-differences.' + ext), dpi=180)
    plt.close(fig)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run', default='data/runs/labor-a-gpu-300-v003')
    p.add_argument('--backup', required=True)
    p.add_argument('--output', required=True)
    args = p.parse_args()
    run = ROOT / args.run; backup = ROOT / args.backup; out = ROOT / args.output
    if out.exists():raise FileExistsError('Choose a new analysis directory; previous evidence is never overwritten')
    out.mkdir(parents=True)
    sync = read(run / 'sync-receipt.json'); integrity = {'periodic_snapshot': verify_entries(run, sync['entries'])}
    final = read(backup / 'integrity-receipt.json')
    assert sha(backup / 'remote-evidence.tar.gz') == final['archive_sha256']
    manifest = read(backup / 'evidence/snapshot-manifest.json')
    integrity['final_export'] = verify_entries(backup / 'evidence', manifest['entries'])
    shutdown = read(backup / 'shutdown-receipt.json')
    assert not shutdown['remaining_experiment_processes'] and not shutdown['gpu_compute_processes']
    profile = read(run / 'frozen-profile.json'); config = profile['profile']
    dataset = ROOT / config['benchmark']; dataset_manifest = read(dataset / 'manifest.json')
    assert sha(dataset / 'manifest.json') == profile['benchmark_sha256']
    for name, expected in dataset_manifest['files'].items():assert sha(dataset / name) == expected
    for name, expected in profile['source_sha256'].items():assert sha(ROOT / 'src/vnlegal' / name) == expected
    corpus = ROOT / 'data/kb/labor-a-handoff-continuation-v001/combined/corpus'
    assert sha(corpus / 'manifest.json') == profile['corpus_sha256']
    corpus_manifest = read(corpus / 'manifest.json')
    for name, expected in corpus_manifest['files'].items():assert sha(corpus / name) == expected
    sources = {d['source_id']: d for d in jsonl(corpus / 'documents.jsonl')}
    chunks = {d['chunk_id']: d for d in jsonl(corpus / 'chunks.jsonl')}
    questions = {phase: {q['query_id']:q for q in jsonl(dataset / (phase + '.jsonl'))} for phase in ('dev','test')}
    for key in ('query_id','question','source_url'):
        a={normalized(q[key]) for q in questions['dev'].values()}
        b={normalized(q[key]) for q in questions['test'].values()}
        assert not a & b
    all_rows = {}; reports = {}; journals = {}; raw_rows = []; audit_counts = Counter()
    for phase in ('dev','test'):
        folder = run / phase
        rows = [read(f) for f in sorted((folder / 'results').glob('*.json'))]
        reports[phase] = read(folder / 'report.json'); all_rows[phase] = rows
        assert len(rows) == len(questions[phase]) * 3
        assert {(r['query_id'],r['variant']) for r in rows} == {(qid,v) for qid in questions[phase] for v in VARIANTS}
        assert len(list((folder / 'groups').glob('*.json'))) == len(questions[phase])
        recalculated = summary(rows)
        for variant in VARIANTS:
            for name, result in recalculated[variant]['metrics'].items():
                old = reports[phase]['systems'][variant]['metrics'][name]
                assert old['n'] == result['n'] and close(old['mean'], result['mean'])
        for row in rows:
            q = questions[phase][row['query_id']]
            assert row['experiment_id'] == profile['experiment_id']
            for key in ('cohort','qrel_level','upstream_split','previously_exposed'):assert row[key] == q[key]
            assert row['status'] in ('completed','abstained')
            retrieval_name = hashlib.sha256(json.dumps([row['query_id'],row['variant']],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            # The repository digest uses canonical JSON; locate saved retrieval by metadata
            # if the exact representation ever differs rather than guessing a result.
            retrieval_path = folder / 'retrieval' / (retrieval_name+'.json')
            if not retrieval_path.exists():
                from vnlegal.rag.storage import digest
                retrieval_path = folder / 'retrieval' / (digest([row['query_id'],row['variant']])+'.json')
            retrieval = read(retrieval_path)
            assert retrieval['query_id'] == row['query_id'] and retrieval['variant'] == row['variant']
            for context in (retrieval['context'], row['context']):check_context(context,chunks,sources)
            for name, value in metric_retrieval(q,retrieval['context'],sources).items():
                assert close(row['metrics'][name], value) and close(retrieval['metrics'][name], value)
            for name, value in metric_retrieval(q,row['context'],sources).items():assert close(row['metrics']['final_context_'+name],value)
            for name, value in answer_scores(row['answer']['answer'],q['gold_answers']).items():assert close(row['metrics'][name],value)
            assert row['answer']['answer'] == '\n'.join(c['text'] for c in row['answer']['claims'])
            if row['variant']=='legalgraphrag':
                assert [t['role'] for t in row['trace']] == ['researcher','auditor','adjudicator_qa']
                assert {c['chunk_id'] for c in row['context']} <= {c['chunk_id'] for c in retrieval['context']}
            if row['judge_status']=='completed':
                j=row['automatic_judgments']
                if row['answer']['claims']:
                    calculated=semantic_metrics(row['answer']['claims'],j['verdicts'],len(j['reference']))
                    for name,value in calculated.items():assert close(row['metrics'][name],value)
                else:assert row['metrics']['claim_correctness_f1']==0
            audit_counts[phase+'_rows_recomputed']+=1
        journals[phase],jr=journal_audit(folder);raw_rows.extend(jr)
    integrity.update(recomputed=dict(audit_counts),source_hashes_match=True,dataset_hashes_match=True,
                     source_spans_match=True,dev_test_disjoint=True,
                     extension_results=len(list((run/'extension/results').glob('*.json'))))
    assert integrity['extension_results']==0
    save(out/'integrity-audit.json',integrity)
    csv_file(out/'raw-call-audit.csv',list(raw_rows[0]),raw_rows)
    report=reports['test'];rows=all_rows['test'];indexed={(r['query_id'],r['variant']):r for r in rows}
    retention={}
    for left,right in [('legalgraphrag','vector'),('legalgraphrag','naive-graph'),('naive-graph','vector')]:
        levels={}
        for level in ('article','document'):
            counter=Counter()
            for qid,q in questions['test'].items():
                if q['qrel_level']!=level:continue
                a=indexed[qid,left]['metrics'][level+'_recall@5'];b=indexed[qid,right]['metrics'][level+'_recall@5']
                counter['gained' if a>b else 'lost' if a<b else 'tied']+=1
            levels[level]=dict(counter)
        retention[left+'_minus_'+right]=levels
    matched={}
    for left,right in [('legalgraphrag','vector'),('legalgraphrag','naive-graph')]:
        groups=defaultdict(list)
        for qid in questions['test']:
            a,b=indexed[qid,left],indexed[qid,right]
            av,bv=a['metrics'].get('claim_correctness_f1'),b['metrics'].get('claim_correctness_f1')
            if av is None or bv is None:continue
            groups[a['status']+'__'+b['status']].append(av-bv)
        paired_n=sum(len(v) for v in groups.values())
        matched[left+'_minus_'+right]={k:{'n':len(v),'mean_difference':statistics.mean(v),
              'contribution_to_paired_difference':sum(v)/paired_n} for k,v in groups.items()}
    premise=Counter()
    for row in rows:
        for verdict in row.get('automatic_judgments',{}).get('verdicts',[]):
            premise['judged_claims']+=1;premise['premises_supported_true']+=verdict['premises_supported']
            premise['premises_supported_false']+=not verdict['premises_supported']
    errors=[r for r in rows if r.get('judge_status')=='error']
    assert len(errors)==1 and errors[0]['query_id']=='vle:qa:test:4599' and errors[0]['variant']=='vector'
    err=errors[0];question=questions['test'][err['query_id']]
    errdir=out/'judge-error-preserved';errdir.mkdir()
    save(errdir/'original-result.json',err);save(errdir/'question.json',question)
    save(errdir/'frozen-profile.json',profile)
    related=[]
    for directory in (run/'test/judge-calls').iterdir():
        req=read(directory/'request.json');payload=json.loads(req['body']['messages'][1]['content'])
        if payload.get('question')==question['question']:
            shutil.copytree(directory,errdir/'judge-calls'/directory.name)
            related.append({'journal_id':directory.name,'role':req['role'],'validated':(directory/'completed.json').exists()})
    save(errdir/'related-journals.json',related)
    (errdir/'README.md').write_text('''# Lượt Judge cần chấm bổ sung sau này

- Query: `vle:qa:test:4599`; hệ thống: `vector`; trạng thái sinh đáp án: completed.
- Lỗi: JSON Schema ValidationError; `reference_ids` có phần tử 11 bị lặp.
- Giữ nguyên raw, request, timing, đáp án, context, reference và cấu hình đóng băng.
- Không xóa phần tử lặp để biến lỗi thành điểm hợp lệ; không sửa kết quả gốc.
- Chưa thực hiện lần chấm bổ sung nào. Không chạy inference trên máy cá nhân.
- Nếu chấm lại sau này: dùng máy GPU được cho phép, ghi thành một evaluation revision
  mới với model/config/hash và lý do chấm lại; giữ báo cáo gốc và phân biệt kết quả bổ sung.
''',encoding='utf-8')
    raw_judge=journals['test']['judge-calls']
    accounted={key:sum(report['systems'][v]['usage']['judge_usage'][key] for v in VARIANTS) for key in ('prompt_tokens','output_tokens')}
    discrepancy={key:raw_judge[key]-accounted[key] for key in accounted}
    findings={'retrieval_win_loss':retention,'claim_f1_status_decomposition_exploratory':matched,
              'premise_flag_counts':dict(premise),'journals':journals,
              'judge_tokens_missing_from_original_report':discrepancy,
              'single_gold_for_every_question':all(len(q['gold_source_ids'])==1 for q in questions['test'].values()),
              'errors':[{'query_id':e['query_id'],'variant':e['variant'],'judge_error_type':e['judge_error_type']} for e in errors]}
    save(out/'analysis-findings.json',findings)
    long=[]
    for cohort,systems in [('all',report['systems'])]+list(report['cohorts'].items()):
        for variant,system in systems.items():
            for name,d in system['metrics'].items():long.append(dict(cohort=cohort,variant=variant,metric=name,n=d['n'],mean=d['mean']))
    csv_file(out/'all-metrics.csv',['cohort','variant','metric','n','mean'],long)
    contrasts=[]
    for cohort,cs in report['paired_bootstrap_ci95'].items():
        for contrast,values in cs.items():
            for name,d in values.items():contrasts.append(dict(cohort=cohort,contrast=contrast,metric=name,n=d['n'],mean=d['mean'],ci95_low=d['ci95'][0] if d['ci95'] else None,ci95_high=d['ci95'][1] if d['ci95'] else None))
    csv_file(out/'paired-bootstrap-ci95.csv',list(contrasts[0]),contrasts)
    plot(out,report,retention)
    names=['Vector RAG','Naive Graph RAG','LegalGraphRAG QA']
    lines=['# Phân tích benchmark GPU thuê — primary300', '',
      'Phân tích ngoại tuyến từ dữ liệu đã lưu; không gọi model, embedding, API hay chạy lại benchmark. '
      'Các báo cáo gốc được giữ nguyên. Điểm Judge là đánh giá tự động cùng backbone, chưa được người chấm xác nhận.', '',
      '## 1. Bảo toàn dữ liệu và kết thúc phiên chạy', '',
      f"- Bản đồng bộ định kỳ: {len(sync['entries']):,} tệp; thời điểm UTC `{sync['synced_at']}`; kiểm tra lại không có sai hash.",
      f"- Archive cuối: {final['verified_files']:,} tệp, {final['verified_bytes']:,} byte; thời điểm xác minh UTC `{final['verified_at']}`.",
      f"- SHA-256 archive: `{final['archive_sha256']}`.",
      f"- Dừng tiến trình lúc UTC `{shutdown['stopped_at']}`; không còn tiến trình thí nghiệm hay compute process trên GPU.",
      '- Mốc thuê dự kiến là 11:51:20 ngày 03/12/2026 giờ Việt Nam. Bản đồng bộ cuối và archive hoàn tất sau mốc này, khi SSH vẫn còn truy cập được; không khẳng định đã xuất toàn bộ trước hạn.',
      '- Không chạy thêm 100 câu. Không xóa dữ liệu máy thuê. Việc kết thúc hợp đồng/tính phí của nhà cung cấp chưa được thao tác.',
      '- Đã kiểm tra lại 1.020 dòng kết quả Dev+Test, journal raw/receipt, hash nguồn code và dataset, span context so với corpus. Không có uncertain request thiếu raw trong lần chạy chính.', '',
      '## 2. Phạm vi thí nghiệm', '',
      '- ViLegalExperts revision `'+dataset_manifest['revision']+'`; Dev40 lấy từ Train; primary300 gồm Test205 + Train95.',
      '- Bộ chính có 207 qrel mức điều luật và 93 qrel mức văn bản; mỗi câu chỉ có một gold source. Dev và Test không trùng ID, câu chuẩn hóa hoặc URL.',
      '- 204/205 câu Test đã từng được đo retrieval/baseline; không phải blind holdout hoàn toàn mới. Cần báo cáo Test205 và Train95 riêng.',
      '- Cả ba dùng Qwen3:4B, thinking off, context16.384; BGE-M3 INT8/corpus/graph cố định; năm chunk và tối đa 10.000 ký tự evidence.',
      '- LegalGraphRAG ở đây là candidate-source QA adapter: Researcher chọn nguồn → Auditor lọc nguồn → Adjudicator QA trả lời. Có đủ 300 trace cho mỗi vai trò; không phải đánh giá pipeline LJP đã duyệt pháp lý.',
      '- Không có ablation để tách riêng đóng góp từng Agent; không có nhãn multi-hop hay temporal để kết luận về các năng lực đó.', '',
      '## 3. Retrieval trước Agent', '',
      'Recall@k: tỷ lệ gold source tìm thấy trong k nguồn đầu. MRR: nghịch đảo thứ hạng gold đầu tiên. '
      'nDCG@5: chất lượng thứ hạng có chiết khấu. Đơn vị xếp hạng là source sau loại trùng, không phải mọi chunk riêng lẻ. '
      'Qrel văn bản gom các điều cùng document_id về cùng văn bản. Không trộn hai mức hạt thành một điểm chính.', '']
    for level,title in [('article','Điều luật (207 câu)'),('document','Văn bản (93 câu)')]:
        lines += ['### '+title,'',table(['Metric']+names,[[m]+[cell(report['systems'][v],level+'_'+k) for v in VARIANTS] for m,k in [('Recall@1','recall@1'),('Recall@3','recall@3'),('Recall@5','recall@5'),('MRR','mrr'),('nDCG@5','ndcg@5'),('All-gold-in-context','all_gold_in_context')]]),'']
    lines += [
      '- Vector đứng đầu Recall@3/5, MRR và nDCG@5 ở cả hai mức; Recall@1 bằng nhau.',
      '- LegalGraphRAG so với Vector: mất gold ở 23 câu mức điều và 12 câu mức văn bản, không có câu được lợi ở Recall@5. So với Naive Graph: mất thêm 14 câu mức điều, mức văn bản bằng nhau trước Agent.',
      '- Sau Agent, LegalGraphRAG giữ 94/207 gold điều luật và 59/93 gold văn bản; trước Agent là 94/207 và 60/93. Có thêm một gold văn bản bị lọc mất. Agent không bổ sung evidence ngoài tập đã truy hồi.',
      '- Tất cả chỉ có một gold và không quá năm nguồn context, nên All-gold-in-context trùng Recall@5; không phải bằng chứng độc lập về suy luận đa bước.', '',
      '## 4. Chất lượng trả lời và grounding', '',
      'Macro-average theo câu. Claim Precision là tỷ lệ claim được Judge gán reference=supported; '
      'Recall là tỷ lệ claim tham chiếu được phủ qua reference_ids; F1 tính trên từng câu rồi lấy trung bình. '
      'Precision/grounding không xác định khi abstain; Recall/F1 của abstain bằng 0. '
      'Lượt Judge lỗi bị thiếu điểm, không tự điền 0. Token F1 dùng token từ theo khoảng trắng sau chuẩn hóa, không phải tokenizer Qwen.', '',
      table(['Metric']+names,[[title]+[cell(report['systems'][v],key) for v in VARIANTS] for title,key in [
       ('Claim Precision','claim_correctness_precision'),('Claim Recall','claim_correctness_recall'),('Claim F1','claim_correctness_f1'),
       ('Exact Match','exact_match'),('Token F1','token_f1'),('Faithfulness','faithfulness'),
       ('Citation Support Precision','citation_support_precision'),('Citation Support Coverage','citation_support_coverage'),
       ('Contradiction Rate ↓','contradiction_rate'),('Unsupported Premise Rate ↓','unsupported_premise_rate')]]),'',
      '- Faithfulness: tỷ lệ claim được context hỗ trợ. Citation Precision: tỷ lệ citation được Judge chấm hỗ trợ; Coverage: tỷ lệ claim có citation được chấm hỗ trợ. Đây là tính nhất quán với nguồn ứng viên, không xác nhận nguồn đúng/đủ hay luật đang có hiệu lực.',
      '- Exact Match đều 0: không có đáp án trùng hoàn toàn văn bản tham chiếu sau chuẩn hóa. Điều này không tự chứng minh mọi câu sai; câu trả lời đã bị giới hạn ngắn trong khi nhiều tham chiếu dài.',
      '- **Unsupported Premise bị bão hòa 100% ở cả ba:** toàn bộ 2.398 claim đã chấm đều có premises_supported=false (Vector737, Naive841, LegalGraph820). Giữ nguyên số đo, nhưng không dùng để xếp hạng hay kết luận mọi câu chứa giả định sai. Chưa xác định nguyên nhân; cần hiệu chuẩn prompt/nhãn/Judge bằng người chấm.',
      '- Điểm Claim/grounding phụ thuộc Qwen3:4B tự chấm cùng backbone sinh đáp án và reference extractor giới hạn 12 claim. Chưa có đánh giá độc lập để kiểm chứng độ chính xác của Judge.', '',
      '## 5. Coverage và lỗi', '',
      table(['Chỉ số']+names,[[label]+[str(value(report['systems'][v])) for v in VARIANTS] for label,value in [
          ('Số câu trả lời',lambda s:s['statuses'].get('completed',0)),
          ('Số câu abstain',lambda s:s['statuses'].get('abstained',0)),
          ('Answer Rate',lambda s:pct(s['answer_rate'])),('Abstention Rate',lambda s:pct(s['abstention_rate'])),
          ('Generation Error Rate',lambda s:pct(s['generation_error_rate'])),('Judge Error Rate',lambda s:pct(s['judge_error_rate']))]]),'',
      '- Answer Rate đo mức độ trả lời, không phải độ đúng. LegalGraph trả lời nhiều hơn Vector42 câu và Naive13 câu; không tự kết luận ít abstain luôn tốt.',
      '- Lỗi duy nhất: Vector, query `vle:qa:test:4599`, đã sinh đáp án nhưng Judge lặp ID11 trong reference_ids. Raw/request/timing/reference/context/đáp án và cấu hình được chép riêng vào `judge-error-preserved/`. Chưa chấm lại, chưa sửa raw.', '',
      '## 6. Hiệu suất', '',
      table(['Chỉ số']+names,[
          ['Mean answer latency (s)']+[f"{report['systems'][v]['answer_seconds']['mean']:.3f}" for v in VARIANTS],
          ['Median (s)']+[f"{report['systems'][v]['answer_seconds']['median']:.3f}" for v in VARIANTS],
          ['P95 (s)']+[f"{report['systems'][v]['answer_seconds']['p95']:.3f}" for v in VARIANTS],
          ['Generation LLM calls']+[str(report['systems'][v]['generation_calls']) for v in VARIANTS],
          ['Generation prompt tokens']+[str(report['systems'][v]['usage']['generation_usage']['prompt_tokens']) for v in VARIANTS],
          ['Generation output tokens']+[str(report['systems'][v]['usage']['generation_usage']['output_tokens']) for v in VARIANTS],
          ['Generation replay']+[str(report['systems'][v]['generation_replays']) for v in VARIANTS]]),'',
      '- Latency gồm retrieval + Agent + sinh đáp án + thời gian chờ, loại Judge; hai worker trên cùng GPU. Không phải phép đo tải dịch vụ hay tốc độ single-user độc lập.',
      '- LegalGraph có 3 lần gọi sinh/câu so với 1 ở baseline; mean latency khoảng 2,16× Vector và 1,98× Naive. Không quy thời gian đó thành chi phí API vì không dùng API trả phí.',
      '- Main wall time 5.522,36 giây (~92,04 phút); Dev825,77 giây (~13,76 phút). Không cộng latency ba hệ thống để suy ra wall time vì có song song.',
      '- Main có 1.500 raw generation và 986 raw Judge (300 reference extraction +686 blind checker). Có reuse reference và Judge giống hệt; không coi replay là suy luận mới. Judge latency/token phân bổ theo hệ thống chịu ảnh hưởng thứ tự reuse nên không dùng xếp hạng chi phí từng RAG.',
      f"- Kiểm tra raw phát hiện báo cáo gốc thiếu token của lượt Judge không hợp lệ: {discrepancy['prompt_tokens']:,} prompt +{discrepancy['output_tokens']:,} output. Tổng Judge đúng theo raw là {raw_judge['prompt_tokens']:,} prompt +{raw_judge['output_tokens']:,} output. Giữ báo cáo gốc; số điều chỉnh chỉ nằm trong bản phân tích này.", '',
      '## 7. Paired bootstrap 95%', '',
      '10.000 lần bootstrap theo cặp cùng query; dùng CI đã lưu từ máy GPU. Chênh lệch dưới đây là điểm phần trăm. '
      'CI chứa/chạm 0 không đủ căn cứ khẳng định khác biệt. Chưa điều chỉnh đa kiểm định; đọc theo hướng thăm dò, không chọn riêng metric có lợi.', '']
    ci_rows=[]
    for contrast,label in [('legalgraphrag_minus_vector','LegalGraph − Vector'),('legalgraphrag_minus_naive-graph','LegalGraph − Naive')]:
        for key in ('claim_correctness_f1','token_f1','faithfulness','contradiction_rate','article_recall@5','document_recall@5'):
            d=report['paired_bootstrap_ci95']['all'][contrast][key]
            ci_rows.append([label,key,str(d['n']),f"{100*d['mean']:+.2f}",f"[{100*d['ci95'][0]:+.2f}; {100*d['ci95'][1]:+.2f}]"])
    lines += [table(['So sánh','Metric','n cặp','Δ (đpt)','95% CI'],ci_rows),'',
      '- Claim F1 LegalGraph cao hơn Vector trong phép chấm tự động, nhưng chưa có khác biệt rõ với Naive Graph. Token F1 cũng không cho thấy LegalGraph vượt Naive.',
      '- Chênh lệch Faithfulness nhỏ và CI chứa 0 ở cả hai so sánh. Contradiction thấp hơn Naive trong CI thăm dò trên 237 cặp cùng có điểm; không được quy thành ưu thế an toàn pháp lý chung.',
      '- Recall@5 của LegalGraph thấp hơn Vector ở cả hai mức, CI không chứa 0. Đây là hạn chế đo được của retriever hiện tại.', '',
      '## 8. Hai cohort phải báo cáo riêng', '']
    cohort_rows=[]
    for cohort,systems in report['cohorts'].items():
        for v in VARIANTS:
            s=systems[v]
            cohort_rows.append([cohort,LABELS[v],str(s['total']),cell(s,'claim_correctness_f1'),cell(s,'token_f1'),cell(s,'article_recall@5'),cell(s,'document_recall@5')])
    lines += [table(['Cohort','Hệ thống','Số câu','Claim F1','Token F1','Article R@5','Document R@5'],cohort_rows),'',
      '- Không gọi điểm trộn300 là điểm official Test. Trên Test205, Claim F1 LegalGraph55,42% và Naive55,20% gần nhau; Token F1 LegalGraph30,92% thấp hơn Naive31,99%. Chênh lệch này không thay thế CI theo cohort trong CSV.', '',
      '## 9. Phân tích coverage bổ sung (thăm dò, không đổi metric chính)', '',
      'Claim F1 cho abstain bằng0, nên điểm tổng hợp phản ánh cả độ đúng lẫn việc có trả lời. Bảng phân rã sau dùng cùng các cặp có điểm; '
      'không phải ablation và không xác lập quan hệ nhân quả. Tổng contribution bằng chênh lệch F1 paired. Nhóm cùng trả lời có chọn lọc, không đại diện toàn bộ300.', '']
    decomp=[]
    for contrast,groups in matched.items():
        for status,d in groups.items():decomp.append([contrast,status,str(d['n']),f"{100*d['mean_difference']:+.2f}",f"{100*d['contribution_to_paired_difference']:+.2f}"])
    lines += [table(['So sánh','Trạng thái trái__phải','n','Mean ΔF1 (đpt)','Đóng góp ΔF1 tổng (đpt)'],decomp),'',
      '## 10. Kết luận có thể và chưa thể rút ra', '',
      '**Điểm mạnh quan sát được:** LegalGraph trả lời nhiều câu hơn; Claim F1/Token F1 tổng hợp cao hơn Vector. '
      'Grounding tự động cao trên các câu có trả lời và Judge hợp lệ; Contradiction thấp hơn Naive trong phép so sánh thăm dò có cặp.', '',
      '**Điểm yếu quan sát được:** retrieval kém hơn Vector; thiếu gold bị đưa khỏi context; sau Agent mất thêm một gold văn bản; '
      'latency gần gấp đôi và số lần gọi sinh gấp ba; chưa chứng minh Claim F1 tốt hơn Naive. Metric Unsupported Premise chưa có giá trị phân biệt.', '',
      '**Giải thích dựa trên code:** hai graph retriever giữ hai vector seed rồi giới hạn candidate theo liên kết source/entity hoặc source adjacency. '
      'Việc giới hạn pool có thể loại các vector top5 còn lại. LegalGraph không sử dụng edge rule/fact để suy luận trực tiếp ở adapter này, '
      'và Researcher/Auditor chỉ lọc tập chunk hiện có. Phù hợp với mất Recall đo được; chưa có ablation để kết luận nguyên nhân duy nhất là KB hay thuật toán.', '',
      '**Không được kết luận:** LegalGraph tốt nhất toàn diện, ba Agent đã chứng minh suy luận pháp lý đúng, graph giải quyết multi-hop/temporal, '
      'hay kết quả đủ dùng production. Chưa có blind human review và độc lập Judge.', '',
      '**Việc để lại cho phiên sau, chưa thực hiện:** chấm bổ sung duy nhất lượt Judge lỗi trên GPU được phép; blind review mẫu20 query/60 đáp án đã chuẩn bị; '
      'hiệu chuẩn Unsupported Premise và Judge; sau đó mới thiết kế thí nghiệm ablation/fallback retrieval và tập holdout mới.', '',
      '## Tệp kèm theo', '',
      '- `integrity-audit.json`: kiểm tra toàn vẹn và tái tính metric ngoại tuyến.',
      '- `all-metrics.csv`: toàn bộ metric cùng mẫu số, tách all/Test/Train.',
      '- `paired-bootstrap-ci95.csv`: mọi contrast/metric/cohort và CI đã lưu.',
      '- `raw-call-audit.csv`: từng request/raw/receipt, role và token thực tế.',
      '- `analysis-findings.json`: phân rã coverage, thắng/thua retrieval, journal và token thiếu.',
      '- `objective-comparison.png/.svg`, `paired-differences.png/.svg`: biểu đồ từ điểm đã lưu.',
      '- `judge-error-preserved/`: hồ sơ chấm bổ sung; dữ liệu thật chỉ nằm trong data/, không đưa vào Git.',
      '- Báo cáo, hình và checkpoint gốc: `'+run.relative_to(ROOT).as_posix()+'`.',
      '- Archive cuối: `'+backup.relative_to(ROOT).as_posix()+'`.', '']
    (out/'README.md').write_text('\n'.join(lines),encoding='utf-8')
    output_entries=[{'path':f.relative_to(out).as_posix(),'bytes':f.stat().st_size,'sha256':sha(f)} for f in sorted(out.rglob('*')) if f.is_file()]
    save(out/'analysis-manifest.json',{'created_at':datetime.now(timezone.utc).isoformat(),'inference_calls':0,
         'source_experiment_id':profile['experiment_id'],'entries':output_entries})
    print(json.dumps({'analysis':str(out),'checks':'passed','files':len(output_entries),'judge_errors_preserved':len(errors),
          'offline_inference_calls':0,'premise_flags':dict(premise),'token_discrepancy':discrepancy,
          'retention':retention,'status_decomposition':matched},ensure_ascii=False))


if __name__=='__main__':main()
