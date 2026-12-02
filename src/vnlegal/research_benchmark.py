"""Resume a frozen, local-only six-variant candidate QA evaluation."""
from datetime import datetime, timezone
import csv
import json
from pathlib import Path
import time

from .file_lock import acquire, release
from .graph import GraphSnapshot
from .onnx_embedding import OnnxBgeEmbedding
from .rag.benchmark import load_benchmark
from .rag.experiment import evaluation_sources
from .rag.index import Retriever, pack_context
from .rag.metrics import answer_scores, distribution
from .rag.storage import digest, file_digest, read_json, write_json
from .research_metrics import bootstrap_difference, judge_answer, retrieval_metrics, summary
from .research_qa import ADAPTER, VARIANTS, CandidateGraphRetrieval, RecordedLocalModel, execute, local_tokenizer


class DevEvaluationError(RuntimeError):
    """A saved dev error requires reconciliation before further generation."""


def prepare_inputs(root):
    """Reproduce prerequisites explicitly; never download models or start services."""
    from .benchmark_sources import acquire as acquire_sources, prepare as prepare_questions
    from .handoff_continue import extend
    from .candidate_kb import build as build_kb
    from .rag.index import build_index
    root=Path(root).resolve();paths=inputs(root)
    restored=root/'data/restored/kb-handoff-v001'
    source=root/'data/benchmarks/labor-a-criminal-1200-v001/source'
    acquire_sources(source)
    if not paths['benchmark'].exists():
        prepare_questions(source,restored/'data/kb/labor-a-common-corpus-20261201-v002/corpus',
            restored/'data/benchmarks/vilegalexperts-200-v001/prepared-v002',paths['benchmark'])
    combined=extend(restored,root/'data/kb/labor-a-handoff-continuation-v001')
    embedding=OnnxBgeEmbedding(paths['model'],paths['cache'],threads=4,batch_size=1,workers=4)
    if not (paths['index']/'manifest.json').exists():
        build_index(combined/'corpus',paths['index'],embedding=embedding)
    if not paths['graph'].exists():
        build_kb(root,combined,paths['benchmark'],paths['graph'].parent,ontology_embedding=embedding)


def inputs(root):
    return dict(corpus=root/'data/kb/labor-a-handoff-continuation-v001/combined/corpus',
        index=root/'data/kb/labor-a-handoff-bge-index-v001',
        graph=root/'data/kb/labor-a-handoff-semantic-kb-v001/bound-candidate.json',
        benchmark=root/'data/benchmarks/labor-a-criminal-1200-v001/prepared',
        model=root/'data/restored/kb-handoff-v001/data/models/bge-m3-xenova-int8-4de132583038',
        cache=root/'data/restored/kb-handoff-v001/data/embeddings/bge-m3-int8-corpus-v002')


def identity(root, paths, split):
    manifest, questions = load_benchmark(paths['benchmark'],split)
    pins = read_json(root/'data/models/labor-b-models.json')['models']
    code = ['research_benchmark.py','research_qa.py','research_metrics.py','research_reuse.py','rag/index.py']
    value = dict(adapter=ADAPTER,split=split,questions=len(questions),variants=list(VARIANTS),
        top_k=5,max_context_chars=10000,benchmark_id=manifest['benchmark_id'],
        corpus_manifest_sha256=file_digest(paths['corpus']/'manifest.json'),
        index_manifest_sha256=file_digest(paths['index']/'manifest.json'),graph_sha256=file_digest(paths['graph']),
        generator=dict(model='qwen3:8b',revision=pins['qwen3:8b'],temperature=0,seed=20261202),
        local_replay_policy='Exact role, query, payload, schema and model request; replays separately counted',
        tokenizer_sha256=file_digest(root/'data/models/qwen3-tokenizer-inventory.json'),
        local_runtime_sha256=file_digest(root/'data/models/local-qa-runtime.json'),
        scientific_status='candidate_source_qa_research_not_legal_review',production_ready=False,
        source_code_sha256={n:file_digest(root/'src/vnlegal'/n) for n in code})
    value['experiment_id']=digest(value)
    return value, questions


def save_bound(path,value):
    if path.exists():
        if read_json(path)!=value:
            raise ValueError('Frozen configuration changed; use a new experiment directory')
    else:write_json(path,value,exclusive=True)


def checked_contexts(retriever,contexts):
    for c in contexts:
        original=retriever.chunk_by_id[c['chunk_id']]
        if any(c[k]!=original[k] for k in ('source_id','start','end','text')):
            raise ValueError('Context changed from corpus')
        if retriever.sources[c['source_id']]['text'][c['start']:c['end']]!=c['text']:
            raise ValueError('Context source span mismatch')


def retrieve(root,paths,folder,manifest,questions,stop):
    model=OnnxBgeEmbedding(paths['model'],paths['cache'],threads=4,batch_size=1,workers=4)
    retriever=Retriever(paths['corpus'],paths['index'],embedding=model)
    graph=GraphSnapshot.load(paths['graph'])
    project=CandidateGraphRetrieval(graph,retriever)
    directory=folder/'retrieval';directory.mkdir(exist_ok=True)
    for number,q in enumerate(questions):
        for family in ('vector','naive-graph','project-graph'):
            if stop.exists():return False
            path=directory/(digest([q['query_id'],family])+'.json')
            if path.exists():
                row=read_json(path)
                if row['query_id']!=q['query_id'] or row['family']!=family or row['experiment_id']!=manifest['experiment_id']:
                    raise ValueError('Changed retrieval record identity')
                checked_contexts(retriever,row['context'])
                continue
            started=time.monotonic()
            chunks=(project.retrieve(q['question'],excluded_case_ids=q.get('excluded_case_ids',[]),
                        excluded_group_ids=q.get('excluded_group_ids',[])) if family=='project-graph' else
                    retriever.retrieve(q['question'],top_k=5,graph=family=='naive-graph',
                        excluded_case_ids=q.get('excluded_case_ids',[]),excluded_group_ids=q.get('excluded_group_ids',[])))
            contexts=pack_context(chunks,10000)
            checked_contexts(retriever,contexts)
            ranked=list(dict.fromkeys(c['source_id'] for c in contexts))
            metrics=retrieval_metrics(evaluation_sources(q,ranked,retriever),q['gold_source_ids'],q['qrel_level'])
            write_json(path,dict(experiment_id=manifest['experiment_id'],query_id=q['query_id'],family=family,
                context=contexts,ranked_source_ids=ranked,metrics=metrics,seconds=time.monotonic()-started,
                corpus_snapshot=retriever.manifest['snapshot_id'],model_calls=0,
                previously_exposed=q.get('previously_exposed',False),upstream_split=q.get('upstream_split')),exclusive=True)
        if number%20==0:
            write_json(folder.parent/'driver-state.json',dict(status='running',split=manifest['split'],
                phase='retrieval',completed_questions=number+1,expected_questions=len(questions),
                saved_retrieval_records=len(list(directory.glob('*.json'))),
                updated_at=datetime.now(timezone.utc).isoformat(),extraction_started=False,paid_api_calls=0))
            print(json.dumps(dict(event='retrieval',split=manifest['split'],query_id=q['query_id'])),flush=True)
    return True


def generate(root,folder,manifest,questions,stop):
    directory=folder/'results';directory.mkdir(exist_ok=True)
    tokenizer=local_tokenizer(read_json(root/'data/models/qwen3-tokenizer-inventory.json'))
    model=RecordedLocalModel(folder/'model-calls',manifest['generator']['revision'],tokenizer=tokenizer)
    judges=RecordedLocalModel(folder/'judge-calls',manifest['generator']['revision'],tokenizer=tokenizer)
    from .rag.corpus import load_corpus
    _,documents,_=load_corpus(inputs(root)['corpus'])
    from types import SimpleNamespace
    source_lookup=SimpleNamespace(sources={d['source_id']:d for d in documents})
    for q in questions:
        for variant in VARIANTS:
            if stop.exists():return False
            path=directory/(digest([q['query_id'],variant])+'.json')
            if path.exists():
                row=read_json(path)
                if row['experiment_id']!=manifest['experiment_id'] or row['query_id']!=q['query_id'] or row['variant']!=variant:
                    raise ValueError('Changed saved QA identity')
                if manifest['split']=='dev' and (row['status']=='request_error' or row.get('judge_status')=='error'):
                    raise DevEvaluationError('Saved dev error requires explicit reconciliation')
                continue
            family=variant if variant in ('vector','naive-graph') else 'project-graph'
            retrieval=read_json(folder/'retrieval'/(digest([q['query_id'],family])+'.json'))
            if (retrieval['experiment_id']!=manifest['experiment_id'] or retrieval['query_id']!=q['query_id']
                    or retrieval['family']!=family):
                raise ValueError('QA retrieval input identity changed')
            model.scope=dict(query_id=q['query_id'])
            started=time.monotonic();before=model.calls;before_judges=judges.calls
            before_replays,before_judge_replays=model.replays,judges.replays
            row=dict(query_id=q['query_id'],variant=variant,experiment_id=manifest['experiment_id'],
                metrics=dict(retrieval['metrics']),previously_exposed=q.get('previously_exposed',False),
                upstream_split=q.get('upstream_split'),status='requesting')
            try:
                answer,context,trace=execute(q,variant,retrieval['context'],model)
                row.update(answer=answer,context=context,trace=trace,
                    status='abstained' if answer['abstain'] else 'completed')
                ranked=list(dict.fromkeys(c['source_id'] for c in context))
                final_metrics=retrieval_metrics(evaluation_sources(q,ranked,source_lookup),q['gold_source_ids'],q['qrel_level'])
                row['metrics'].update({'final_context_'+k:v for k,v in final_metrics.items()})
                row['metrics'].update(answer_scores(answer['answer'],q['gold_answers']))
                try:
                    semantics,judgments=judge_answer(q,answer,context,judges)
                    row['metrics'].update(semantics)
                    row['automatic_judgments']=judgments
                except Exception as exc:
                    row['judge_status']='error';row['judge_error_type']=type(exc).__name__
                # Evidence IDs are valid by contract; semantic support is measured independently.
                row['metrics']['citation_id_validity']=1. if answer['claims'] else None
            except Exception as exc:
                row.update(status='request_error',error_type=type(exc).__name__)
            row.update(seconds=time.monotonic()-started,generation_calls=model.calls-before,
                judge_calls=judges.calls-before_judges,generation_replays=model.replays-before_replays,
                judge_replays=judges.replays-before_judge_replays,paid_api_calls=0)
            write_json(path,row,exclusive=True)
            progress=dict(status='running',split=manifest['split'],phase='generate',query_id=q['query_id'],
                variant=variant,saved_results=len(list(directory.glob('*.json'))),
                expected_results=manifest['questions']*len(VARIANTS),updated_at=datetime.now(timezone.utc).isoformat(),
                extraction_started=False,paid_api_calls=0)
            write_json(folder.parent/'driver-state.json',progress)
            print(json.dumps(dict(event='qa',split=manifest['split'],query_id=q['query_id'],variant=variant,
                status=row['status'],seconds=round(row['seconds'],2))),flush=True)
            if manifest['split']=='dev' and (row['status']=='request_error' or row.get('judge_status')=='error'):
                report(folder,manifest)
                raise DevEvaluationError('Dev output retained; reconcile before more generation')
    return True


def report(folder,manifest):
    records=[read_json(p) for p in sorted((folder/'results').glob('*.json'))]
    retrieval=[read_json(p) for p in sorted((folder/'retrieval').glob('*.json'))]
    systems=summary(records)
    retrieve_rows=[dict(r,variant=r['family'],status='retrieval_only') for r in retrieval]
    expected=manifest['questions']*len(VARIANTS)
    status='completed' if len(records)==expected else 'incomplete'
    if any(r['status']=='request_error' or r.get('judge_status')=='error' for r in records):status='completed_with_errors' if len(records)==expected else 'incomplete'
    comparisons={}
    for variant in VARIANTS[1:]:
        comparisons[variant]={}
        for metric in ('article_recall@5','document_recall@5','faithfulness','claim_correctness_f1',
                       'citation_support_precision','citation_support_coverage','unsupported_premise_rate'):
            a={r['query_id']:r.get('metrics',{}).get(metric) for r in records if r['variant']==variant}
            b={r['query_id']:r.get('metrics',{}).get(metric) for r in records if r['variant']=='vector'}
            comparisons[variant][metric]=bootstrap_difference(a,b)
    result=dict(status=status,expected_results=expected,actual_results=len(records),
        systems=systems,retrieval_systems=summary(retrieve_rows),paired_differences_vs_vector=comparisons,
        fresh_test_systems=summary([r for r in records if not r.get('previously_exposed')]),
        previously_exposed_systems=summary([r for r in records if r.get('previously_exposed')]),
        automatic_judge=True,judge_shares_generator_backbone=True,legal_review_complete=False,
        production_ready=False,paid_api_calls=0)
    result['retrieval_records']=len(retrieval)
    result['expected_retrieval_records']=manifest['questions']*3
    result['retrieval_complete']=len(retrieval)==manifest['questions']*3
    result['reused_retrieval_records']=sum(bool(r.get('retrieval_reused')) for r in retrieval)
    result['retrieval_paired_differences_vs_vector']={}
    for variant in ('naive-graph','project-graph'):
        differences={}
        for level in ('article','document'):
            for suffix in ('recall@1','recall@3','recall@5','mrr','ndcg@5','all_gold_in_context'):
                metric=level+'_'+suffix
                a={r['query_id']:r['metrics'].get(metric) for r in retrieval if r['family']==variant}
                b={r['query_id']:r['metrics'].get(metric) for r in retrieval if r['family']=='vector'}
                differences[metric]=bootstrap_difference(a,b)
        result['retrieval_paired_differences_vs_vector'][variant]=differences
    result['fresh_retrieval_systems']=summary([r for r in retrieve_rows if not r.get('previously_exposed')])
    result['previously_exposed_retrieval_systems']=summary([r for r in retrieve_rows if r.get('previously_exposed')])
    usage={}
    for kind in ('model-calls','judge-calls'):
        receipts=[read_json(p) for p in (folder/kind).glob('*/completed.json')]
        usage[kind]=dict(completed_calls=len(receipts),prompt_tokens=sum(r.get('prompt_tokens') or 0 for r in receipts),
            output_tokens=sum(r.get('output_tokens') or 0 for r in receipts),
            incomplete_requests=sum(not (p.parent/'completed.json').exists() for p in (folder/kind).glob('*/request.json')))
    result['local_usage']=usage
    for v,s in systems.items():
        s['seconds']=distribution([r['seconds'] for r in records if r['variant']==v])
        s['seconds_without_replays']=distribution([r['seconds'] for r in records if r['variant']==v
            and not r.get('generation_replays') and not r.get('judge_replays')])
    result['latency_policy']='Observed wall time; exact request replays are counted and must not be compared as fresh model inference.'
    write_json(folder/'report.json',result)
    with (folder/'per-query.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        fields=['query_id','variant','status','judge_status','seconds','generation_calls','judge_calls',
                'generation_replays','judge_replays','previously_exposed','upstream_split']
        metric_names=sorted({key for r in records for key in r.get('metrics',{})})
        writer=csv.DictWriter(stream,fieldnames=fields+metric_names)
        writer.writeheader()
        for r in records:writer.writerow(dict({k:r.get(k) for k in fields},**r.get('metrics',{})))
    with (folder/'retrieval-per-query.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        fields=['query_id','family','seconds','previously_exposed','upstream_split']
        metric_names=sorted({key for r in retrieval for key in r.get('metrics',{})})
        writer=csv.DictWriter(stream,fieldnames=fields+metric_names)
        writer.writeheader()
        for r in retrieval:writer.writerow(dict({k:r.get(k) for k in fields},**r.get('metrics',{})))
    text=['# Benchmark hình sự: retrieval và QA trên nguồn ứng viên','',
        f'Trạng thái: **{status}**. {len(records)}/{expected} kết quả QA; {len(retrieval)} lượt retrieval.','',
        'Nhãn upstream chưa được review pháp lý. Judge tự động dùng cùng backbone với generator.',
        'Không coi điểm citation ID hoặc EM/token-F1 là bằng chứng lập luận đúng.','',
        '| Phương án | Số kết quả | Trả lời | Trạng thái |','|---|---:|---:|---|']
    for v,s in systems.items():text.append(f'| {v} | {s["total"]} | {s["answer_coverage"]:.2%} | {json.dumps(s["statuses"])} |')
    text+=['','## Retrieval trước agents','',
        '| Phương án | Qrel | n | Recall@1 | Recall@3 | Recall@5 | MRR | nDCG@5 |',
        '|---|---|---:|---:|---:|---:|---:|---:|']
    for variant,system in result['retrieval_systems'].items():
        for level in ('article','document'):
            names=[level+'_'+name for name in ('recall@1','recall@3','recall@5','mrr','ndcg@5')]
            scores=[system['metrics'].get(name,dict(n=0,mean=None)) for name in names]
            values=['—' if score['mean'] is None else f'{score["mean"]:.4f}' for score in scores]
            text.append('| '+' | '.join([variant,level,str(scores[0]['n'])]+values)+' |')
    text+=['','## QA và kiểm tra khẳng định tự động','',
        '| Phương án | Claim F1 | Faithfulness | Citation precision | Citation coverage | Unsupported premises |',
        '|---|---:|---:|---:|---:|---:|']
    for variant,system in systems.items():
        names=('claim_correctness_f1','faithfulness','citation_support_precision','citation_support_coverage','unsupported_premise_rate')
        scores=[system['metrics'].get(name,dict(n=0,mean=None)) for name in names]
        values=['—' if score['mean'] is None else f'{score["mean"]:.4f} (n={score["n"]})' for score in scores]
        text.append('| '+' | '.join([variant]+values)+' |')
    text+=['','Chi tiết metric và mẫu số trong report.json; dữ liệu từng câu trong per-query.csv và results/.',
        'Sơ đồ và biểu đồ trong figures/. Đây là nghiên cứu local, không phải benchmark official hoặc KB verified.']
    (folder/'README.md').write_text('\n'.join(text)+'\n',encoding='utf-8')
    from .benchmark_figures import render
    render(folder/'figures',records or retrieve_rows)
    return result


def run(root,output,*,phase='all',split=None,resume=False,retrieval_from=None):
    root,output=Path(root).resolve(),Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    paths=inputs(root);stop=output/'stop-requested.json'
    with (output/'driver.lock').open('a') as lock:
        acquire(lock)
        try:
            source_receipt=output/'retrieval-source.json'
            if retrieval_from is not None:
                retrieval_from=(root/retrieval_from).resolve()
                if not retrieval_from.is_relative_to(root) or retrieval_from==output:
                    raise ValueError('Reuse source must be a distinct workspace run')
                save_bound(source_receipt,dict(path=retrieval_from.relative_to(root).as_posix()))
            elif source_receipt.exists():retrieval_from=root/read_json(source_receipt)['path']
            if stop.exists():
                if not resume:raise ValueError('Stop marker retained; use explicit resume')
                stop.rename(output/('resumed-stop-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json'))
            for current_split in ([split] if split else ['dev','test']):
                folder=output/current_split;folder.mkdir(exist_ok=True)
                manifest,questions=identity(root,paths,current_split)
                if retrieval_from is not None:
                    manifest.pop('experiment_id')
                    manifest['retrieval_parent_manifest_sha256']=file_digest(retrieval_from/current_split/'manifest.json')
                    manifest['experiment_id']=digest(manifest)
                save_bound(folder/'manifest.json',manifest)
                if current_split=='test' and phase in ('all','generate'):
                    dev_report=read_json(output/'dev/report.json')
                    if dev_report['status']!='completed':
                        raise ValueError('Complete dev QA and resolve errors before held-out test generation')
                    save_bound(output/'frozen-protocol.json',dict(dev_manifest_sha256=file_digest(output/'dev/manifest.json'),
                        dev_report_sha256=file_digest(output/'dev/report.json'),test_manifest_sha256=file_digest(folder/'manifest.json')))
                write_json(output/'driver-state.json',dict(status='running',split=current_split,phase=phase,
                    updated_at=datetime.now(timezone.utc).isoformat(),extraction_started=False,paid_api_calls=0))
                if retrieval_from is not None and phase!='report' and not stop.exists():
                    from .research_reuse import reuse_retrieval
                    reuse_retrieval(root,paths,retrieval_from/current_split,folder,manifest,questions)
                stopped = stop.exists()
                if not stopped and phase in ('all','retrieval') and retrieval_from is None:
                    stopped = not retrieve(root,paths,folder,manifest,questions,stop)
                if not stopped and phase in ('all','generate'):
                    stopped = not generate(root,folder,manifest,questions,stop)
                if stopped:
                    write_json(output/'driver-state.json',dict(status='operator_stopped',split=current_split,phase=phase,
                        updated_at=datetime.now(timezone.utc).isoformat(),extraction_started=False,paid_api_calls=0))
                    break
                result=report(folder,manifest)
                write_json(output/'driver-state.json',dict(status='retrieval_complete' if phase=='retrieval' else result['status'],split=current_split,phase=phase,
                    actual_results=result['actual_results'],expected_results=result['expected_results'],
                    updated_at=datetime.now(timezone.utc).isoformat(),extraction_started=False,paid_api_calls=0))
        except Exception as exc:
            write_json(output/'driver-state.json',dict(status='failed',error_type=type(exc).__name__,
                updated_at=datetime.now(timezone.utc).isoformat(),extraction_started=False,paid_api_calls=0))
            raise
        finally:release(lock)
