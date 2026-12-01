"""Read back restored real KB and rerun the fixed dev40 retrieval without generation."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.graph import GraphSnapshot
from vnlegal.rag.index import Retriever
from vnlegal.rag.experiment import run
from vnlegal.rag.storage import read_json,read_rows,write_json
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--workspace',type=Path,default=Path.cwd())
p.add_argument('--output',default='data/runs/handoff-restored-dev40-v001')
a=p.parse_args();root=a.workspace.resolve()
corpus=root/'data/kb/labor-a-common-corpus-20261201-v002/corpus'
kb=root/'data/kb/labor-a-candidate-kb-20261201-v002'
counts={}
expected=read_json(kb/'report.json')
for layer in ('fact','rule','ontology','merged'):
    graph=GraphSnapshot.load(kb/(layer+'-candidate.json'))
    counts[layer]=dict(nodes=len(graph.nodes),edges=len(graph.edges))
    assert counts[layer]['nodes']==expected[layer]['nodes'] and counts[layer]['edges']==expected[layer]['edges']
    assert not any(n['verified'] for n in graph.nodes.values())
    assert not any(e['verified'] for e in graph.edges.values())
    del graph
retriever=Retriever(corpus,kb/'index')
report=run(retriever,root/'data/benchmarks/vilegalexperts-200-v001/prepared-v002',root/a.output,
    split='dev',variants=('vector','naive-graph'),mode='retrieval',top_k=5,max_context_chars=10000)
rows=[read_json(f) for f in (root/a.output/'results').glob('*.json')]
assert len(rows)==80 and all(r['status']=='retrieval_only' for r in rows)
spans=0
for row in rows:
    assert not row.get('model_calls') and not row.get('billed_tokens')
    for context in row['context']:
        doc=retriever.sources[context['source_id']]
        assert doc['text'][context['start']:context['end']]==context['text'];spans+=1
original={f.name:read_json(f) for f in (root/'data/runs/labor-a-retrieval-dev40-tfidf-v002/results').glob('*.json')}
assert len(original)==80
for f in (root/a.output/'results').glob('*.json'):
    row=read_json(f);prior=original[f.name]
    assert row['metrics']==prior['metrics'] and row['retrieved_source_ids']==prior['retrieved_source_ids']
result=dict(queries=40,records=80,verified_context_spans=spans,metrics_and_rankings_match=True,graph_counts=counts,generation_api_calls=0)
write_json(root/a.output/'handoff-validation.json',result);print(json.dumps(result,indent=2))
