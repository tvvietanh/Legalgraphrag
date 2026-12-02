"""Standalone, reproducible diagrams and data figures; no generated bitmap assets."""
from pathlib import Path


def render(output, records):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch
    from .research_metrics import summary
    output = Path(output)
    output.mkdir(parents=True,exist_ok=True)
    flows = {
        'data-validation': [('Pinned source','Hash + duplicate audit','Frozen dev/test','Corpus + candidate KB','BGE index','Six-system evaluation'),
            [('A','B'),('B','C'),('C','D'),('D','E'),('E','F')]],
        'six-variants': [('Vector / naive graph','Project graph evidence','Researcher selector','Auditor selector','QA adjudicator','Cited answer / abstain'),
            [('A','F'),('B','C'),('B','D'),('B','E'),('C','D'),('D','E'),('E','F')]],
        'evidence-checks': [('Source hash + span','Citation ID validity','Claim support','Reference correctness','Premise support','Metrics + coverage'),
            [('A','B'),('B','C'),('C','D'),('D','E'),('E','F')]],
    }
    for name,(labels,edges) in flows.items():
        ids = list('ABCDEF')
        text = 'flowchart TD\n' + ''.join(f'    {i}["{label}"]\n' for i,label in zip(ids,labels))
        text += ''.join(f'    {a} --> {b}\n' for a,b in edges)
        (output/(name+'.mmd')).write_text(text,encoding='utf-8')
        fig,ax=plt.subplots(figsize=(12,5))
        positions={i:(((n%3) if n<3 else (5-n))*4,(1-n//3)*3) for n,i in enumerate(ids)}
        for i,label in zip(ids,labels):
            x,y=positions[i]
            ax.add_patch(FancyBboxPatch((x,y),3,1,boxstyle='round,pad=.15',facecolor='#e5efff',edgecolor='#28568c'))
            ax.text(x+1.5,y+.5,label,ha='center',va='center',fontsize=10,wrap=True)
        for a,b in edges:
            xa,ya=positions[a];xb,yb=positions[b]
            if ya==yb:
                direction=1 if xb>xa else -1
                start=(xa+1.5+direction*1.7,ya+.5);end=(xb+1.5-direction*1.7,yb+.5)
            else:
                start=(xa+1.5,ya-.2);end=(xb+1.5,yb+1.2)
            ax.annotate('',xy=end,xytext=start,
                arrowprops=dict(arrowstyle='->',color='#28568c',connectionstyle='arc3,rad=0'))
        ax.set(xlim=(-.5,11.8),ylim=(-1,5));ax.axis('off');fig.tight_layout()
        for ext in ('svg','png'):
            fig.savefig(output/(name+'.'+ext),dpi=180,bbox_inches='tight')
        plt.close(fig)
    # Six explicit lanes disambiguate single-agent ablations from the full pipeline.
    lanes=[('vector','Dense vector','Source QA'),('naive-graph','Dense + source/entity graph','Source QA'),
        ('graph-agent1','Candidate project graph','Researcher → Source QA'),
        ('graph-agent2','Candidate project graph','Auditor → Source QA'),
        ('graph-agent3','Candidate project graph','QA Adjudicator'),
        ('legalgraphrag','Candidate project graph','Researcher → Auditor → QA Adjudicator')]
    fig,ax=plt.subplots(figsize=(14,7))
    for i,(variant,retrieval,roles) in enumerate(lanes):
        y=5-i
        for x,label,width in [(0,variant,2.5),(3.3,retrieval,3.2),(7.3,roles,5.1)]:
            ax.add_patch(FancyBboxPatch((x,y),width,.55,boxstyle='round,pad=.08',facecolor='#e5efff',edgecolor='#28568c'))
            ax.text(x+width/2,y+.275,label,ha='center',va='center',fontsize=9)
        for start,end in [(2.65,3.12),(6.65,7.12)]:
            ax.annotate('',xy=(end,y+.275),xytext=(start,y+.275),arrowprops=dict(arrowstyle='->'))
    ax.set(xlim=(-.2,12.6),ylim=(-.5,6));ax.axis('off');fig.tight_layout()
    for ext in ('svg','png'):fig.savefig(output/('six-variants.'+ext),dpi=180,bbox_inches='tight')
    plt.close(fig)
    (output/'six-variants.mmd').write_text('flowchart LR\n'+''.join(
        f'    V{i}["{v}"] --> R{i}["{r}"] --> A{i}["{a}"]\n' for i,(v,r,a) in enumerate(lanes)),encoding='utf-8')
    systems=summary(records)
    for metric in ('article_recall@5','document_recall@5','faithfulness','claim_correctness_f1','citation_support_precision'):
        available=[(v,s['metrics'][metric]) for v,s in systems.items() if s['metrics'].get(metric,{}).get('mean') is not None]
        if not available:
            continue
        fig,ax=plt.subplots(figsize=(10,4))
        ax.bar([v for v,_ in available],[m['mean'] for _,m in available],color='#28568c')
        for n,(_,m) in enumerate(available):ax.text(n,m['mean']+.02,f'n={m["n"]}',ha='center')
        ax.set(ylim=(0,1.15),ylabel=metric,title='Candidate research evaluation; upstream labels unreviewed')
        ax.tick_params(axis='x',rotation=20);fig.tight_layout()
        for ext in ('svg','png'):fig.savefig(output/(metric.replace('@','-')+'.'+ext),dpi=180)
        plt.close(fig)
