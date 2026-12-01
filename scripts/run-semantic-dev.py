"""Managed offline BGE-M3 index build followed automatically by the fixed dev40 run."""
import argparse
from datetime import datetime,timezone
from pathlib import Path
import fcntl
import json
import math
import os
import time
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.onnx_embedding import OnnxBgeEmbedding
from vnlegal.rag.index import build_index,Retriever
from vnlegal.rag.experiment import run
from vnlegal.rag.storage import read_json,write_json,file_digest
from vnlegal.rag.benchmark import load_benchmark,normalized

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('action',choices=['run','status','stop'])
p.add_argument('--workspace',type=Path,required=True)
a=p.parse_args();root=a.workspace.resolve()
output=root/'data/runs/labor-a-retrieval-dev40-bge-m3-int8-v001';output.mkdir(parents=True,exist_ok=True)
state_path=output/'driver-state.json';lock_path=output/'driver.lock';stop=output/'stop-requested.json'
cache=root/'data/embeddings/bge-m3-int8-corpus-v002'
model_path=root/'data/models/bge-m3-xenova-int8-4de132583038'
corpus=root/'data/kb/labor-a-common-corpus-20261201-v002/corpus'
index=root/'data/kb/labor-a-bge-m3-int8-index-v001'
benchmark=root/'data/benchmarks/vilegalexperts-200-v001/prepared-v002'
def active():
    with lock_path.open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);return False
        except BlockingIOError:return True
if a.action=='status':
    state=read_json(state_path) if state_path.exists() else {'status':'not_started'}
    state.update(driver_active=active())
    if (cache/'progress.json').exists():state['embedding_progress']=read_json(cache/'progress.json')
    print(json.dumps(state,ensure_ascii=False,indent=2));raise SystemExit(0)
if a.action=='stop':
    write_json(stop,{'reason':'operator_requested','requested_at':datetime.now(timezone.utc).isoformat()})
    print('Stop requested; completed embeddings/results are retained.');raise SystemExit(0)
with lock_path.open('a') as lock:
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:print('Semantic driver is already active.');raise SystemExit(2)
    if stop.exists():stop.rename(output/('resumed-stop-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json'))
    state={'status':'starting','pid':os.getpid(),'corpus':str(corpus.relative_to(root)),
        'index':str(index.relative_to(root)),'generation_api_calls':0,'started_at':datetime.now(timezone.utc).isoformat()}
    def save(status,**details):
        state.update(status=status,updated_at=datetime.now(timezone.utc).isoformat(),**details);write_json(state_path,state)
    try:
        model=OnnxBgeEmbedding(model_path,cache,threads=4,batch_size=1,workers=4)
        model.stop_file=stop
        save('encoding_corpus',model_id=model.model_id,model_revision=model.revision,inference=model.inference_config)
        if index.exists() and not (index/'manifest.json').exists():
            # Preserve interrupted artifacts rather than overwriting/deleting them.
            index.rename(index.with_name(index.name+'-interrupted-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')))
        started=time.monotonic()
        if not index.exists():build_index(corpus,index,embedding=model)
        save('loading_dense_index',index_build_seconds=time.monotonic()-started)
        if stop.exists():raise InterruptedError('Operator stopped')
        retriever=Retriever(corpus,index,embedding=model)
        save('running_dev40',corpus_snapshot=retriever.manifest['snapshot_id'],chunks=len(retriever.chunks))
        report=run(retriever,benchmark,output,embedding=model,split='dev',variants=('vector','naive-graph'),
            mode='retrieval',top_k=5,max_context_chars=10000,stop_file=stop)
        if report.get('stop_reason'):raise InterruptedError('Experiment stopped')
        records=[read_json(f) for f in (output/'results').glob('*.json')]
        if len(records)!=80 or any(r['status']!='retrieval_only' for r in records):raise ValueError('Incomplete dev40 run')
        if any(r.get('model_calls') or r.get('billed_tokens') for r in records):raise ValueError('Generation was not authorized')
        baseline=root/'data/runs/labor-a-retrieval-dev40-tfidf-v002'
        bm=read_json(baseline/'manifest.json');dm=read_json(output/'manifest.json')
        for key in ('corpus_snapshot','benchmark_id','split','top_k','max_context_chars','retrieval_metrics_version'):
            if bm[key]!=dm[key]:raise ValueError('Baseline and dense protocols differ')
        _,questions=load_benchmark(benchmark,'dev');by_query={q['query_id']:q for q in questions}
        spans=0
        for row in records:
            q=by_query[row['query_id']];gold=set(q['gold_source_ids']);ranked=[]
            for sid in row['retrieved_source_ids']:
                d=retriever.sources[sid]
                canonical=('document:'+normalized(d['document_id']) if d.get('document_id') else sid) if q['qrel_level']=='document' else sid
                if canonical not in ranked:ranked.append(canonical)
            scores={f'recall@{k}':len(set(ranked[:k])&gold)/len(gold) for k in (1,3,5)}
            scores['mrr']=next((1/(i+1) for i,sid in enumerate(ranked) if sid in gold),0)
            ideal=sum(1/math.log2(i+2) for i in range(min(5,len(gold))))
            scores['ndcg@5']=sum(1/math.log2(i+2) for i,sid in enumerate(ranked[:5]) if sid in gold)/ideal
            for name,value in scores.items():
                if abs(row['metrics'][q['qrel_level']+'_'+name]-value)>1e-12:raise ValueError('Independent metric verification failed')
            for c in row['context']:
                d=retriever.sources[c['source_id']]
                if d['text'][c['start']:c['end']]!=c['text']:raise ValueError('Retrieval evidence mismatch')
                spans+=1
        write_json(output/'validation.json',{'records':len(records),'queries':len(by_query),
            'independent_metrics_match':True,'verified_context_spans':spans,
            'no_input_truncation':True,'generation_api_calls':0,'protocol_matches_tfidf_baseline':True})
        prior=read_json(baseline/'report.json')
        comparison={'corpus_snapshot':dm['corpus_snapshot'],'questions':40,'generation_api_calls':0,
            'dense_model':{'model_id':model.model_id,'revision':model.revision,'conversion':'Xenova ONNX INT8','pooling':'cls','normalized':True},
            'tfidf':prior['systems'],'bge_m3_int8':report['systems'],
            'limitations':['Local40-dev pilot; no200-test evaluation','INT8 conversion is not FP32 BAAI weights',
                'No index tuning,reranker or generation was applied','Article and document labels remain separate',
                'Query embeddings are recomputed for both variants; corpus embeddings are cached']}
        write_json(output/'tfidf-vs-bge-comparison.json',comparison)
        lines=['# BGE-M3 INT8 so với TF-IDF trên40 câu dev','',
            'Đã hoàn tất80 lượt truy xuất BGE-M3, không gọi API sinh nội dung. Corpus và protocol giữ nguyên so với TF-IDF.','',
            '| Backend / phương án | Article Recall@5 | Article MRR | Document Recall@5 | Document MRR | Median ms |',
            '|---|---:|---:|---:|---:|---:|']
        for backend,systems in [('TF-IDF',prior['systems']),('BGE-M3 INT8',report['systems'])]:
            for variant in ('vector','naive-graph'):
                s=systems[variant];m=s['metrics']
                lines.append(f'| {backend} / {variant} | {m["article_recall@5"]["mean"]:.2%} | {m["article_mrr"]["mean"]:.4f} | {m["document_recall@5"]["mean"]:.2%} | {m["document_mrr"]["mean"]:.4f} | {1000*s["seconds"]["median"]:.2f} |')
        lines+=['','Đây là bản lượng tử hóa ONNX INT8 từ Xenova/bge-m3; không gọi đó là kết quả FP32 gốc. Không trộn nhãn24 câu điều luật và16 câu văn bản.40 câu dev nhỏ và nhãn upstream chưa được rà soát đầy đủ.','',
            'Vector: tìm chunk theo cosine của embedding. Naive Graph: dùng kết quả dense làm seed và mở rộng1-hop qua nguồn/entity. Chưa chạy Fact/Rule/Ontology hoặc Agent chính thức trong benchmark này.','',
            'Query embedding được tính mới cho mỗi lượt để tránh lợi thế cache cho phương án chạy sau. Không cắt ngắn input âm thầm; input quá8192 tokens sẽ báo lỗi.','',
            'File chính: report.json, tfidf-vs-bge-comparison.json và results/. Raw source/corpus/TF-IDF index không bị thay đổi.']
        (output/'README.md').write_text('\n'.join(lines)+'\n')
        write_json(output/'embedding-provenance.json',{'model_manifest_sha256':file_digest(model_path/'manifest.json'),
            'model_id':model.model_id,'model_revision':model.revision,'inference_config':model.inference_config,
            'maximum_input_tokens_seen':model.max_tokens_seen,'input_truncations':0,
            'query_inferences_this_process':model.query_inferences,'generation_api_calls':0})
        write_json(output/'run-provenance.json',{'source_code_sha256':{
            name:file_digest(Path(__file__).resolve().parents[1]/name) for name in
            ['scripts/run-semantic-dev.py','src/vnlegal/onnx_embedding.py','src/vnlegal/rag/index.py','src/vnlegal/rag/experiment.py']},
            'benchmark_dev_sha256':file_digest(benchmark/'dev.jsonl'),
            'index_manifest_sha256':file_digest(index/'manifest.json'),
            'tfidf_baseline_manifest_sha256':file_digest(baseline/'manifest.json')})
        active=root/'data/kb/labor-a-semantic-index.active.json'
        pointer={'index':str(index.relative_to(root)),'index_manifest_sha256':file_digest(index/'manifest.json'),
            'corpus':str(corpus.relative_to(root)),'corpus_snapshot':retriever.manifest['snapshot_id'],
            'model_id':model.model_id,'model_revision':model.revision,'model_directory':str(model_path.relative_to(root)),
            'dev_report':str((output/'README.md').relative_to(root)),'ontology_updated':False,
            'production_ready':False,'scientific_status':'quantized_dense_dev_pilot'}
        if active.exists() and read_json(active)!=pointer:raise ValueError('Existing active semantic index differs')
        if not active.exists():write_json(active,pointer,exclusive=True)
        save('completed',rows=80,index_manifest_sha256=file_digest(index/'manifest.json'),
            comparison='tfidf-vs-bge-comparison.json',max_tokens_seen=model.max_tokens_seen)
        print(json.dumps({'status':'completed','report':str(output/'README.md')},ensure_ascii=False),flush=True)
    except (KeyboardInterrupt,InterruptedError):
        save('operator_stopped');print('Stopped; cache/checkpoints preserved.');raise SystemExit(2)
    except Exception as exc:
        save('failed',error_type=type(exc).__name__);print('Semantic driver failed: '+type(exc).__name__+'; artifacts preserved.');raise SystemExit(2)
