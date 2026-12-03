"""Read-only scoring of saved benchmark answers/retrieval; writes a NEW report only."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import csv
import hashlib
import importlib.metadata
import inspect
import json
import math
from pathlib import Path
import platform
import statistics
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from vnlegal.saved_metrics import answer_metrics, canonical_sources, paired_ci, retrieval_metrics, summarize, vi_tokens

VARIANTS=['vector','naive-graph','legalgraphrag']
LABELS=['Vector RAG','Naive Graph RAG','LegalGraphRAG QA']
CONTRASTS=[('naive-graph','vector'),('legalgraphrag','vector'),('legalgraphrag','naive-graph')]
DEFAULT_OUTPUT='data/reports/labor-a-gpu-300-v003-supplementary-metrics-v001'


def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def lines(path):return [json.loads(s) for s in Path(path).read_text(encoding='utf-8').splitlines() if s.strip()]
def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()
def dump(path,value):
    with Path(path).open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
def csv_dump(path,fields,rows):
    with Path(path).open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
def table(headers,rows):
    return '\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+['| '+' | '.join(map(str,r))+' |' for r in rows])
def snapshot(roots):
    entries={}
    for root in roots:
        for p in sorted(root.rglob('*')):
            if p.is_file():entries[p.relative_to(ROOT).as_posix()]={'bytes':p.stat().st_size,'sha256':sha(p)}
    return entries
def verify_receipt(root,receipt):
    for e in receipt['entries']:
        p=root/e['path']
        if not p.is_file() or p.stat().st_size!=e['bytes'] or sha(p)!=e['sha256']:
            raise ValueError('Input integrity mismatch: '+str(p))
def equal(a,b):return math.isclose(a,b,abs_tol=1e-12)


def figures(out,report):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    colors=['#31688e','#d59527','#238b6b'];x=np.arange(3)
    fig,axes=plt.subplots(2,2,figsize=(13,8),layout='constrained')
    for ax,names,title in zip(axes.flat,
        [['article_precision_context','article_f1_context'],['article_precision@5','article_f1@5'],
         ['document_precision_context','document_f1_context'],['rouge_l_f1','meteor_exact_vi']],
        ['Article context P/F1 (n=207)','Article fixed-cutoff P@5/F1@5 (n=207)',
         'Document context P/F1 (n=93)','Lexical answer quality (n=300; METEOR adapted)']):
        labels=[n.replace('article_','').replace('document_','') for n in names]
        xx=np.arange(len(names))
        for j,v in enumerate(VARIANTS):
            vals=[report['cohorts']['all'][v]['metrics'][k]['mean'] for k in names]
            bars=ax.bar(xx+(j-1)*.24,vals,.24,color=colors[j],label=LABELS[j])
            for b,val in zip(bars,vals):ax.annotate(f'{val:.3f}',(b.get_x()+b.get_width()/2,val),ha='center',va='bottom',fontsize=8,xytext=(0,3),textcoords='offset points')
        ax.set_xticks(xx,labels);ax.set_ylim(0,1.08);ax.set_title(title);ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
    axes[0,0].legend(fontsize=8)
    for ext in ('png','svg'):fig.savefig(out/('new-metrics-comparison.'+ext),dpi=180)
    plt.close(fig)
    names=['rouge_l_f1','meteor_exact_vi','article_precision@5','article_f1_context','document_f1_context']
    fig,ax=plt.subplots(figsize=(11,5.5),layout='constrained')
    for j,(left,right) in enumerate(CONTRASTS[1:]):
        label=f'LegalGraph QA - {"Vector" if right=="vector" else "Naive Graph"}'
        for i,name in enumerate(names):
            d=report['paired_bootstrap_ci95']['all'][left+'_minus_'+right][name]
            lo,hi=[100*z for z in d['ci95']];y=i+(j-.5)*.22
            ax.plot([lo,hi],[y,y],color=colors[j],linewidth=2)
            ax.scatter([100*d['mean']],[y],color=colors[j],label=label if i==0 else None)
    ax.set_yticks(range(len(names)),names);ax.invert_yaxis();ax.axvline(0,color='#777',linewidth=1)
    ax.set_xlabel('Paired difference (percentage points); unadjusted 95% bootstrap CI')
    ax.set_title('Supplementary metrics: positive favors LegalGraph QA');ax.legend(fontsize=9)
    ax.grid(axis='x',alpha=.2)
    for ext in ('png','svg'):fig.savefig(out/('new-metrics-paired-ci95.'+ext),dpi=180)
    plt.close(fig)


def write_readme(out,report):
    systems=report['cohorts']['all']
    def cell(v,k):
        d=systems[v]['metrics'][k];return f"{100*d['mean']:.2f}% (n={d['n']})"
    content=['# Metric bổ sung từ benchmark primary300 đã lưu','',
      'Báo cáo mới, độc lập với analysis-v001. Chỉ tính toán văn bản và source ID ngoại tuyến; '
      'không chạy model, embedding, retrieval mới, Judge hay BERTScore. Không thay đổi hoặc ghi đè dữ liệu/báo cáo cũ.','',
      '## 1. Dữ liệu, mẫu số và giới hạn so sánh','',
      '- Cùng 900 bản ghi: mỗi hệ thống300 câu; Test205 + Train95; 207 câu qrel điều luật, 93 câu qrel văn bản. Dev không nằm trong điểm chính.',
      '- Có 160 lượt abstain (Vector77, Naive48, LegalGraph35). Đáp án rỗng nhận ROUGE-L/METEOR bằng0 và vẫn thuộc mẫu số300.',
      '- Lượt Judge lỗi `vle:qa:test:4599` của Vector vẫn được tính metric mới: đáp án và retrieval đã lưu đầy đủ. Không chấm lại hay sửa lỗi Judge.',
      '- Cả300 câu có đúng một gold answer và một gold source. Phương pháp hỗ trợ nhiều reference bằng cách chọn ROUGE-L theo F1 cao nhất và METEOR cao nhất; trên dữ liệu này không có lựa chọn nhiều reference.',
      '- Phương án đề xuất là Full QA adapter với ba vai trò; đây không phải đánh giá native reviewed LJP pipeline. Dataset trộn Test/Train; 204/205 câu Test đã từng đo retrieval/baseline. Không gọi là official Test hay blind holdout mới.',
      '- Paper ViLegalExpert nêu tên các metric nhưng không cung cấp cutoff IR, tokenizer metric hay cấu hình ROUGE-L/METEOR trong phần đánh giá đã kiểm tra. Các lựa chọn dưới đây là protocol công khai của báo cáo này, không khẳng định tái lập chính thức điểm paper.',
      '- QA trong paper được cung cấp associated legal context; ở đây dùng context do từng RAG truy hồi và đáp án đã giới hạn tối đa4 claim. Corpus, task setting, cỡ mẫu và lịch sử tiếp xúc khác nhau: không so sánh ngang điểm với bảng của paper.','',
      '## 2. Công thức và ý nghĩa retrieval','',
      'Với S là tập nguồn đã lưu theo thứ tự (loại trùng), G là gold và H=|S∩G|:',
      '- **Precision context = H/|S|**: tỷ lệ nguồn thực nhận khớp gold. Context rỗng nhận0.',
      '- **Recall context = H/|G|**: tỷ lệ gold tìm thấy.',
      '- **Retrieval F1 context = 2PR/(P+R)**: cân bằng Precision/Recall của từng câu. Không phải Claim F1.',
      '- **Precision@k = |S[:k]∩G|/k**, k=1/3/5. Vị trí thiếu không được tính đúng; không đổi mẫu số thành min(k,|S|).',
      '- **Recall@k = |S[:k]∩G|/|G|**; **F1@k = 2P@k·R@k/(P@k+R@k)**.',
      '- **MRR saved context = mean(1/rank của gold đầu tiên)**; không thấy thì0. Chỉ xét danh sách đã lưu tối đa5 nguồn; không suy ra thứ hạng ngoài context hoặc gọi là MRR full-corpus.',
      '- Precision/F1 được tính từng câu rồi macro-average, không lấy F1 của Precision/Recall trung bình. Khi P+R=0 thì F1=0.',
      '- Qrel điều luật dùng source_id; qrel văn bản ánh xạ document_id giống protocol cũ, giữ nguyên nguồn case không có document_id. Không trộn hai mức hạt thành điểm retrieval chính.',
      '- Bảng chính dùng trước Agent. CSV/JSON có thêm final_context_* sau Agent. Agent chỉ lọc evidence; Precision cao hơn do ít nguồn hơn không tự chứng minh Recall tốt hơn.','']
    for level,title in [('article','Điều luật — 207 câu'),('document','Văn bản — 93 câu')]:
        keys=['precision_context','recall_context','f1_context','precision@1','precision@3','precision@5','f1@1','f1@3','f1@5','mrr_saved_context']
        content+=['### '+title,'',table(['Metric']+LABELS,[[k]+[cell(v,level+'_'+k) for v in VARIANTS] for k in keys]),'']
    content+=['## 3. ROUGE-L, METEOR và tiếng Việt','',
      '- Tokenizer chung: Unicode NFC → casefold → regex Unicode `\\w+`. Giữ dấu và số, bỏ ký tự phân cách/dấu câu; không bỏ stopword, không tách từ bằng model. Đây là surface/syllable token, không phải phân đoạn từ tiếng Việt đầy đủ. Dạng NFC/NFD tương đương; “điều” và “dieu” khác nhau.',
      '- **ROUGE-L** dùng LCS của toàn chuỗi token, không phải substring liên tục hay bag-of-words. P_L=LCS/|answer|; R_L=LCS/|reference|; F1=2P_LR_L/(P_L+R_L), beta=1. Không dùng rougeLsum; không dùng tokenizer chỉ giữ chữ ASCII.',
      '- **METEOR-exact-vi** dùng NLTK3.9.4, alpha=.9, beta=3, gamma=.5. Với m là số token đối sánh và c là số nhóm đối sánh liên tiếp: P=m/|answer|; R=m/|reference|; Fmean=10PR/(R+9P); penalty=.5(c/m)^3; score=(1−penalty)Fmean. Không khớp hoặc đáp án rỗng thì0.',
      '- METEOR dùng identity stemmer và bộ synsets rỗng: không Porter stemming và không WordNet tiếng Anh. Giữ thuật toán alignment/fragmentation của NLTK; đây là bản exact-match thích nghi, không METEOR ngữ nghĩa đầy đủ hay điểm official của tác giả. Ví dụ một token giống hệt có điểm.5 do penalty; không tự chỉnh lên1.',
      '- ROUGE-L thưởng overlap đúng thứ tự; METEOR cân bằng precision/recall và phạt phân mảnh. Cả hai vẫn là proxy lexical: không xác nhận hiệu lực luật, đúng pháp lý hoặc suy luận. Đáp án ngắn/tham chiếu dài có thể làm Recall thấp.','',
      table(['Metric']+LABELS,[[k]+[cell(v,k) for v in VARIANTS] for k in ['rouge_l_precision','rouge_l_recall','rouge_l_f1','meteor_exact_vi']]),'',
      '## 4. Kết quả theo cohort và sau Agent','']
    cohort_rows=[]
    for cohort,ss in report['cohorts'].items():
        if cohort=='all':continue
        for v,label in zip(VARIANTS,LABELS):
            metrics=ss[v]['metrics'];cohort_rows.append([cohort,label,str(ss[v]['total'])]+[f"{100*metrics[k]['mean']:.2f}%" for k in ['rouge_l_f1','meteor_exact_vi']])
    content += [table(['Cohort','Hệ thống','n','ROUGE-L F1','METEOR-exact-vi'],cohort_rows),'',
      table(['Metric sau Agent']+LABELS,[[level+'_'+k]+[cell(v,'final_context_'+level+'_'+k) for v in VARIANTS] for level in ['article','document'] for k in ['precision_context','recall_context','f1_context','mrr_saved_context']]),'',
      '## 5. Chênh lệch theo cặp và diễn giải','',
      'Paired bootstrap theo query:10.000 mẫu, seed20261203, CI95% percentile giống phương pháp báo cáo cũ. '
      'Chưa điều chỉnh đa kiểm định hay tương quan theo cùng điều luật; CI có tính thăm dò. Không gọi là ưu thế nếu CI chứa/chạm0.','']
    ci_rows=[]
    for left,right in CONTRASTS:
        for k in ['rouge_l_f1','meteor_exact_vi','article_precision_context','article_precision@5','article_f1_context','document_f1_context']:
            d=report['paired_bootstrap_ci95']['all'][left+'_minus_'+right][k]
            ci_rows.append([left+' − '+right,k,d['n'],f"{100*d['mean']:+.2f}",f"[{100*d['ci95'][0]:+.2f}; {100*d['ci95'][1]:+.2f}]"])
    content += [table(['So sánh','Metric','n cặp','Δ điểm %','CI95%'],ci_rows),'']
    for metric,desc in [('rouge_l_f1','ROUGE-L F1'),('meteor_exact_vi','METEOR-exact-vi')]:
        for right,label in [('vector','Vector'),('naive-graph','Naive Graph')]:
            d=report['paired_bootstrap_ci95']['all']['legalgraphrag_minus_'+right][metric]
            lo,hi=d['ci95'];verdict='cao hơn trong phép đo lexical này' if lo>0 else 'thấp hơn trong phép đo lexical này' if hi<0 else 'chưa có khác biệt rõ theo CI95%'
            content.append(f"- {desc}: LegalGraph so với {label} {verdict}; Δ={100*d['mean']:+.2f} điểm %, CI[{100*lo:+.2f}; {100*hi:+.2f}].")
    content += ['- Đọc Precision context cùng Precision@5 và Recall: graph có thể tăng độ tập trung nguồn nhưng bỏ mất gold. MRR chỉ được xác nhận lại, không có thêm lần retrieval hoặc cơ hội tìm gold mới.',
      '- Không dùng metric bổ sung để xóa các kết luận bất lợi hay lỗi Judge cũ; không khẳng định hệ thống thắng toàn diện.','',
      '## 6. Tái lập và kiểm toán','',
      'Chạy lại công cụ với --output trỏ tới một thư mục mới; công cụ từ chối thư mục đã tồn tại. '
      'Cần NLTK3.9.4, NumPy và Matplotlib; không cần weights, GPU, WordNet hay model service. Phiên bản và hash triển khai được lưu trong protocol.json.','',
      '```powershell\npython scripts/score-saved-rag-metrics.py --output data/reports/labor-a-gpu-300-v003-supplementary-metrics-v002\n```','',
      '- per-query.jsonl/per-query.csv:900 dòng điểm, giữ trạng thái abstain/Judge lỗi và cohort.',
      '- all-metrics.csv/report.json:macro-average và mẫu số, cả trước/sau Agent.',
      '- paired-bootstrap-ci95.csv:mọi cặp hệ thống/cohort/metric.',
      '- input-manifest.json/integrity-audit.json/output-manifest.json:hash trước/sau và đối chiếu MRR/Recall cũ.',
      '- Biểu đồ PNG/SVG:điểm bổ sung và CI theo cặp. Source audit kèm theo nếu cung cấp --source-audit.',
      '- Công cụ chỉ import module tính metric; không import runtime inference hoặc runner benchmark.','',
      '## 7. Nguồn tham khảo','',
      '1. [ViLegalExpert, arXiv2609.39189v1](https://arxiv.org/abs/2609.39189v1), mục Baselines and Evaluation Metrics. '
      '[Nguồn TeX](https://arxiv.org/src/2609.39189v1). Paper xác nhận tên metric; không chứng minh mọi lựa chọn triển khai của báo cáo này là official.',
      '2. [Dataset ViLegalExperts](https://huggingface.co/datasets/DatNguyenAIML/ViLegalExperts), revision0bb255d8016b3bb8829d5b4b55e8719fd847e034.',
      '3. [Lin2004: ROUGE](https://aclanthology.org/W04-1013/). Biến thể báo cáo ở đây là LCS-F1 với beta1 và tokenizer tiếng Việt được mô tả trên.',
      '4. [NLTK METEOR API](https://www.nltk.org/api/nltk.translate.meteor_score.html), '
      '[mã triển khai](https://www.nltk.org/_modules/nltk/translate/meteor_score.html). Phiên bản thực dùng3.9.4; stemmer/synonym thay bằng identity/empty.',
      '5. [Banerjee & Lavie2005: METEOR](https://aclanthology.org/W05-0909/). Bản thích nghi này không hỗ trợ đối sánh đồng nghĩa hoặc biến thể hình thái ngoài exact match.','']
    (out/'README.md').write_text('\n'.join(content),encoding='utf-8')


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',default='data/runs/labor-a-gpu-300-v003')
    p.add_argument('--old-analysis',default='data/reports/labor-a-gpu-300-v003-analysis-v001')
    p.add_argument('--output',default=DEFAULT_OUTPUT);p.add_argument('--source-audit')
    a=p.parse_args();run=(ROOT/a.run).resolve();old=(ROOT/a.old_analysis).resolve();out=(ROOT/a.output).resolve()
    if out.exists():raise FileExistsError('Refusing to overwrite existing report: '+str(out))
    if not out.is_relative_to(ROOT/'data/reports') or any(out.is_relative_to(x) or x.is_relative_to(out) for x in (run,old)):
        raise ValueError('Output must be a separate data/reports directory')
    import nltk,numpy,matplotlib
    if nltk.__version__!='3.9.4':raise RuntimeError('Requires nltk==3.9.4')
    verify_receipt(run,read(run/'sync-receipt.json'))
    verify_receipt(old,read(old/'analysis-manifest.json'))
    profile=read(run/'frozen-profile.json');dataset=ROOT/profile['profile']['benchmark'];dm=read(dataset/'manifest.json')
    if sha(dataset/'manifest.json')!=profile['benchmark_sha256']:raise ValueError('Changed frozen dataset manifest')
    for name,expected in dm['files'].items():
        if sha(dataset/name)!=expected:raise ValueError('Changed dataset input: '+name)
    corpus=ROOT/'data/kb/labor-a-handoff-continuation-v001/combined/corpus';cm=read(corpus/'manifest.json')
    if sha(corpus/'manifest.json')!=profile['corpus_sha256']:raise ValueError('Changed corpus')
    for name,expected in cm['files'].items():
        if sha(corpus/name)!=expected:raise ValueError('Changed corpus file: '+name)
    questions={q['query_id']:q for q in lines(dataset/'test.jsonl')}
    rows=[read(f) for f in sorted((run/'test/results').glob('*.json'))]
    retrieval={(r['query_id'],r['variant']):r for r in [read(f) for f in sorted((run/'test/retrieval').glob('*.json'))]}
    expected={(qid,v) for qid in questions for v in VARIANTS}
    if len(questions)!=300 or len(rows)!=900 or len(retrieval)!=900 or {(r['query_id'],r['variant']) for r in rows}!=expected or set(retrieval)!=expected:
        raise ValueError('Expected exactly 300 questions x three variants with saved retrieval')
    roots=[run,old,dataset];before=snapshot(roots)
    documents={d['source_id']:d for d in lines(corpus/'documents.jsonl')}
    chunks={c['chunk_id']:c for c in lines(corpus/'chunks.jsonl')}
    out.mkdir(parents=True,exist_ok=False)
    dump(out/'input-manifest.json',before)
    import nltk.translate.meteor_score as meteor
    protocol={'protocol_id':'vnlegal.saved-supplementary.vi-exact.v1','official_vilegalexpert_reproduction':False,
       'model_inference_calls':0,'embedding_calls':0,'retrieval_calls':0,'judge_calls':0,'bertscore_measured':False,
       'normalization':'NFC -> casefold -> Unicode regex \\w+; preserve accents/numbers; no model word segmentation',
       'rouge_l':{'variant':'sequence LCS F1','beta':1,'rougeLsum':False},
       'meteor':{'name':'METEOR-exact-vi','nltk_version':nltk.__version__,'alpha':.9,'beta':3.,'gamma':.5,'stemmer':'identity','wordnet':'empty synsets','implementation_sha256':sha(inspect.getsourcefile(meteor))},
       'retrieval':{'cutoffs':[1,3,5],'precision_at_k_denominator':'fixed k','precision_context_denominator':'actual unique canonical sources','max_saved_sources':5,'empty_context_score':0},
       'aggregation':'per-query macro; all300 and Test205/Train95; article207/document93 separate; abstentions score zero',
       'bootstrap':{'samples':10000,'seed':20261203,'unit':'query','multiplicity_adjusted':False},
       'runtime':{'python':platform.python_version(),'numpy':numpy.__version__,'matplotlib':matplotlib.__version__},
       'source_experiment_id':profile['experiment_id'],
       'implementation_sha256':{str(p.relative_to(ROOT)):sha(p) for p in [Path(__file__).resolve(),ROOT/'src/vnlegal/saved_metrics.py']}}
    dump(out/'protocol.json',protocol)
    if a.source_audit:
        import shutil
        source=(ROOT/a.source_audit).resolve()
        shutil.copytree(source,out/'source-audit')
    scored=[];mrr_checks=recall_checks=span_checks=0
    with (out/'per-query.jsonl').open('x',encoding='utf-8') as stream:
        for i,row in enumerate(rows,1):
            q=questions[row['query_id']];saved=retrieval[row['query_id'],row['variant']]
            if row['experiment_id']!=profile['experiment_id'] or saved['experiment_id']!=profile['experiment_id']:raise ValueError('Experiment identity mismatch')
            for key in ('qrel_level','cohort','upstream_split'):
                if row[key]!=q[key]:raise ValueError('Question metadata mismatch')
            if row['status'] not in ('completed','abstained'):raise ValueError('Unexpected generation error; do not drop it silently')
            answer=row['answer']['answer']
            if row['status']=='abstained' and answer.strip():raise ValueError('Nonempty abstention')
            m={}
            for prefix,context in [('',saved['context']),('final_context_',row['context'])]:
                for c in context:
                    original=chunks[c['chunk_id']]
                    if any(original[k]!=c[k] for k in ['source_id','start','end','text']) or documents[c['source_id']]['text'][c['start']:c['end']]!=c['text']:raise ValueError('Evidence span mismatch')
                    span_checks+=1
                r=retrieval_metrics(canonical_sources(context,q['qrel_level'],documents),q['gold_source_ids'])
                oldprefix=prefix+q['qrel_level']+'_'
                if not equal(r['mrr_saved_context'],row['metrics'][oldprefix+'mrr']):raise ValueError('MRR differs from saved result')
                mrr_checks+=1
                for k in (1,3,5):
                    if not equal(r[f'recall@{k}'],row['metrics'][oldprefix+f'recall@{k}']):raise ValueError('Recall differs from saved result')
                    recall_checks+=1
                m.update({oldprefix+k:v for k,v in r.items()})
            m.update(answer_metrics(answer,q['gold_answers']))
            value={k:row[k] for k in ('query_id','variant','cohort','qrel_level','upstream_split','status','judge_status')}
            value.update(predicted_tokens=len(vi_tokens(answer)),reference_count=len(q['gold_answers']),metrics=m)
            stream.write(json.dumps(value,ensure_ascii=False,allow_nan=False)+'\n');scored.append(value)
            if i%150==0:print(json.dumps({'event':'scored','records':i,'total':900}),flush=True)
    groups={'all':scored,**{c:[r for r in scored if r['cohort']==c] for c in sorted({r['cohort'] for r in scored})}}
    report={'schema_version':'vnlegal.saved-supplementary-metrics.v1','records':len(scored),'protocol':protocol,
            'cohorts':{c:summarize(rs) for c,rs in groups.items()},'paired_bootstrap_ci95':{}}
    ci_rows=[]
    for cohort,rs in groups.items():
        contrasts={};names=sorted({k for row in rs for k in row['metrics']})
        for left,right in CONTRASTS:
            contrasts[left+'_minus_'+right]={}
            for metric in names:
                d=paired_ci({r['query_id']:r['metrics'][metric] for r in rs if r['variant']==left and metric in r['metrics']},
                            {r['query_id']:r['metrics'][metric] for r in rs if r['variant']==right and metric in r['metrics']})
                contrasts[left+'_minus_'+right][metric]=d
                ci_rows.append(dict(cohort=cohort,contrast=left+'_minus_'+right,metric=metric,n=d['n'],mean=d['mean'],ci95_low=d['ci95'][0],ci95_high=d['ci95'][1]))
        report['paired_bootstrap_ci95'][cohort]=contrasts
        print(json.dumps({'event':'bootstrap_complete','cohort':cohort}),flush=True)
    dump(out/'report.json',report)
    long=[dict(cohort=c,variant=v,metric=k,n=d['n'],mean=d['mean']) for c,ss in report['cohorts'].items() for v,s in ss.items() for k,d in s['metrics'].items()]
    csv_dump(out/'all-metrics.csv',['cohort','variant','metric','n','mean'],long)
    csv_dump(out/'paired-bootstrap-ci95.csv',list(ci_rows[0]),ci_rows)
    flat=[dict({k:v for k,v in r.items() if k!='metrics'},**r['metrics']) for r in scored]
    fields=list(dict.fromkeys(k for r in flat for k in r));csv_dump(out/'per-query.csv',fields,flat)
    figures(out,report);write_readme(out,report)
    after=snapshot(roots)
    if before!=after:raise RuntimeError('Protected inputs/reports changed during scoring; outputs not accepted')
    audit={'checked_at':datetime.now(timezone.utc).isoformat(),'protected_files':len(before),'all_input_hashes_unchanged':True,
           'records':len(scored),'rows_by_variant':dict(Counter(r['variant'] for r in scored)),
           'abstentions':dict(Counter(r['variant'] for r in scored if r['status']=='abstained')),
           'judge_error_rows_included':sum(r['judge_status']=='error' for r in scored),
           'mrr_checks_passed':mrr_checks,'recall_checks_passed':recall_checks,'context_spans_checked':span_checks,
           'all_scores_within_0_1':all(0<=v<=1 for r in scored for v in r['metrics'].values()),
           'inference_calls':0,'bertscore_measured':False}
    if not audit['all_scores_within_0_1']:raise ValueError('Metric out of bounds')
    dump(out/'integrity-audit.json',audit)
    dump(out/'output-manifest.json',{'created_at':datetime.now(timezone.utc).isoformat(),'entries':[
       dict(path=p.relative_to(out).as_posix(),bytes=p.stat().st_size,sha256=sha(p)) for p in sorted(out.rglob('*')) if p.is_file()]})
    print(json.dumps({'event':'completed','output':str(out),'audit':audit,
        'answer_metrics':{v:{k:report['cohorts']['all'][v]['metrics'][k] for k in ['rouge_l_f1','meteor_exact_vi']} for v in VARIANTS}},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
