"""Reuse measured retrieval without another embedding inference or mutable inputs."""
from pathlib import Path
from types import SimpleNamespace

from .rag.experiment import evaluation_sources
from .rag.index import Retriever
from .rag.storage import digest,file_digest,read_json,write_json
from .research_metrics import retrieval_metrics


def reuse_retrieval(root,paths,source,folder,manifest,questions):
    root,source,folder=Path(root).resolve(),Path(source).resolve(),Path(folder).resolve()
    if not source.is_relative_to(root) or not folder.is_relative_to(root) or source==folder:
        raise ValueError('Reuse must copy between distinct workspace run folders')
    previous=read_json(source/'manifest.json')
    keys=('adapter','split','questions','top_k','max_context_chars','benchmark_id',
          'corpus_manifest_sha256','index_manifest_sha256','graph_sha256')
    if any(previous.get(k)!=manifest.get(k) for k in keys):
        raise ValueError('Retrieval inputs or protocol changed; saved retrieval cannot be reused')
    report=read_json(source/'report.json')
    if not report.get('retrieval_complete') or report.get('retrieval_records')!=len(questions)*3:
        raise ValueError('Source retrieval is not complete')
    index=read_json(paths['index']/'manifest.json')
    # This object supplies identity only; this path never invokes embedding methods.
    identity=SimpleNamespace(model_id=index['model_id'],revision=index['revision'])
    retriever=Retriever(paths['corpus'],paths['index'],embedding=identity)
    directory=folder/'retrieval';directory.mkdir(parents=True,exist_ok=True)
    hashes={}
    expected={digest([q['query_id'],family])+'.json' for q in questions
              for family in ('vector','naive-graph','project-graph')}
    if {p.name for p in (source/'retrieval').glob('*.json')}!=expected:
        raise ValueError('Source retrieval scope differs from benchmark')
    for q in questions:
        for family in ('vector','naive-graph','project-graph'):
            name=digest([q['query_id'],family])+'.json';original=source/'retrieval'/name
            row=read_json(original);sha=file_digest(original)
            if (row['experiment_id']!=previous['experiment_id'] or row['query_id']!=q['query_id'] or row['family']!=family
                    or row['corpus_snapshot']!=retriever.manifest['snapshot_id']):
                raise ValueError('Source retrieval identity changed')
            cases,groups=set(q.get('excluded_case_ids',[])),set(q.get('excluded_group_ids',[]))
            for c in row['context']:
                chunk=retriever.chunk_by_id[c['chunk_id']]
                if (any(c[k]!=chunk[k] for k in ('source_id','start','end','text'))
                        or retriever.sources[c['source_id']]['text'][c['start']:c['end']]!=c['text']
                        or chunk.get('case_id') in cases or chunk.get('matter_group_id') in groups):
                    raise ValueError('Reused evidence span or exclusion changed')
            ranked=list(dict.fromkeys(c['source_id'] for c in row['context']))
            if ranked!=row['ranked_source_ids'] or row['metrics']!=retrieval_metrics(
                    evaluation_sources(q,ranked,retriever),q['gold_source_ids'],q['qrel_level']):
                raise ValueError('Source retrieval ranks or metrics changed')
            row.update(experiment_id=manifest['experiment_id'],retrieval_reused=True,
                reused_from=dict(experiment_id=previous['experiment_id'],
                    path=original.relative_to(root).as_posix(),sha256=sha),new_embedding_inferences=0)
            target=directory/name
            if target.exists():
                if read_json(target)!=row:raise ValueError('Previously reused retrieval changed')
            else:write_json(target,row,exclusive=True)
            hashes[name]=sha
    receipt=dict(source_manifest_sha256=file_digest(source/'manifest.json'),
        source_report_sha256=file_digest(source/'report.json'),source_experiment_id=previous['experiment_id'],
        records=len(hashes),source_records_sha256=hashes,new_embedding_inferences=0,
        latency_policy='Seconds retained from the measured source run; no new latency measurement.')
    path=folder/'retrieval-reuse.json'
    if path.exists():
        if read_json(path)!=receipt:raise ValueError('Reuse provenance changed')
    else:write_json(path,receipt,exclusive=True)
    return receipt
