"""Standalone scientific figures and a blinded manual review sample."""
import json
from pathlib import Path

from .rag.storage import digest


def render(folder,config,report,rows):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from .rag.benchmark import load_benchmark
    folder=Path(folder);figures=folder/'figures';figures.mkdir(exist_ok=True)
    variants=config['variants'];labels=['Vector RAG','Naive Graph RAG','LegalGraphRAG Full']
    colors=['#31688e','#d59527','#238b6b']
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'axes.spines.top':False,'axes.spines.right':False})
    def save(fig,name):
        fig.savefig(figures/(name+'.svg'),bbox_inches='tight')
        fig.savefig(figures/(name+'.png'),dpi=160,bbox_inches='tight');plt.close(fig)
    def panel(ax,names,titles,systems):
        x=np.arange(len(names));width=.24
        for i,v in enumerate(variants):
            metrics=systems.get(v,{}).get('metrics',{})
            values=[metrics.get(n,{}).get('mean') for n in names]
            bars=ax.bar(x+(i-1)*width,[np.nan if n is None else n for n in values],width,color=colors[i],label=labels[i])
            for bar,key,val in zip(bars,names,values):
                if val is not None:ax.annotate(f'{val:.2f}\nn={metrics[key]["n"]}',(bar.get_x()+bar.get_width()/2,val),ha='center',va='bottom',fontsize=7,xytext=(0,3),textcoords='offset points')
        ax.set_xticks(x,titles);ax.set_ylim(0,1.18);ax.set_yticks([0,.25,.5,.75,1]);ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
    fig,axes=plt.subplots(2,1,figsize=(12,8),layout='constrained')
    for ax,level in zip(axes,['article','document']):
        panel(ax,[level+'_'+m for m in ['recall@1','recall@3','recall@5','mrr','ndcg@5','all_gold_in_context']],['Recall@1','Recall@3','Recall@5','MRR','nDCG@5','All gold'],report['retrieval_systems'])
        ax.set_title('Retrieval before agents — '+level+' qrels');ax.legend(loc='upper right',ncols=3,fontsize=8)
    save(fig,'retrieval')
    fig,axes=plt.subplots(2,1,figsize=(12,8),layout='constrained')
    panel(axes[0],['claim_correctness_precision','claim_correctness_recall','claim_correctness_f1','exact_match','token_f1'],['Claim Precision','Claim Recall','Claim F1','Exact Match','Token F1'],report['systems'])
    axes[0].set_title('Answer quality — provisional 4B self-judge');axes[0].legend(loc='upper right',ncols=3,fontsize=8)
    panel(axes[1],['faithfulness','citation_support_precision','citation_support_coverage','contradiction_rate','unsupported_premise_rate'],['Faithfulness','Citation Precision','Citation Coverage','Contradiction ↓','Unsupported premise ↓'],report['systems'])
    axes[1].set_title('Grounding and reliability; n gives the observed denominator')
    save(fig,'answer-quality')
    fig,ax=plt.subplots(figsize=(10,4),layout='constrained');x=np.arange(3)
    for j,(key,label) in enumerate([('median','Median'),('p95','P95')]):
        values=[(report['systems'].get(v,{}).get('answer_seconds') or {}).get(key) for v in variants]
        ax.bar(x+(j-.5)*.32,[np.nan if v is None else v for v in values],.32,label=label)
    ax.set_xticks(x,labels);ax.set_ylim(bottom=0);ax.set_ylabel('Seconds');ax.set_title('Answer latency: retrieval + agents + generation; Judge excluded');ax.legend();ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
    save(fig,'latency')
    (figures/'protocol.mmd').write_text('flowchart LR\n Q[Same questions] --> V[Vector retrieval]\n Q --> N[Source/entity graph retrieval]\n Q --> L[Candidate three-layer graph retrieval]\n KB[Frozen KB and BGE-M3 index] --> V & N & L\n L --> R[Researcher] --> A[Auditor] --> D[Adjudicator QA]\n V & N --> G[Source QA]\n D & G --> J[Blind claim checker Qwen3 4B]\n REF[Gold isolated to evaluation] --> J\n J --> M[Metrics, paired CI, blinded human review]\n',encoding='utf-8')
    root=Path(__file__).resolve().parents[2]
    benchmark=config['extension_benchmark'] if folder.name=='extension' else config['benchmark']
    _,questions=load_benchmark(root/benchmark,'dev' if folder.name=='dev' else 'test')
    by_id={q['query_id']:q for q in questions};grouped={}
    for r in rows:grouped.setdefault(r['query_id'],{})[r['variant']]=r
    candidates=[qid for qid,rs in grouped.items() if len(rs)==3 and all(r['status']!='request_error' for r in rs.values())]
    selected=sorted(candidates,key=lambda qid:digest([config['seed'],'human-review',qid]))[:20]
    tasks=[];key=[]
    for qid in selected:
        rotation=int(digest(['blind',qid])[:8],16)%3
        order=variants[rotation:]+variants[:rotation];q=by_id[qid]
        tasks.append(dict(query_id=qid,cohort=q['cohort'],question=q['question'],reference_answers=q['gold_answers'],
            answers={chr(65+i):{'answer':grouped[qid][v]['answer'],'context':grouped[qid][v].get('context',[])} for i,v in enumerate(order)},
            review_fields=['claim_correctness','faithfulness','citation_support','contradiction','unsupported_premise','abstention_appropriateness']))
        key.append(dict(query_id=qid,aliases={chr(65+i):v for i,v in enumerate(order)}))
    (folder/'blinded-human-review.jsonl').write_text(''.join(json.dumps(t,ensure_ascii=False)+'\n' for t in tasks),encoding='utf-8')
    (folder/'human-review-key.json').write_text(json.dumps(key,indent=2)+'\n',encoding='utf-8')
