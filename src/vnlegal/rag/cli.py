"""Repository-local CLI for preparing and evaluating reproducible RAG snapshots."""
import argparse
from contextlib import nullcontext
import json
from pathlib import Path
from ..agents.local_model import OllamaEmbedding, OllamaJsonModel
from ..agents.remote_model import configured_credentials, read_remote_profile, remote_model_from_profile
from ..graph import GraphSnapshot
from ..token_budget import TokenLedger
from . import benchmark
from .corpus import build_corpus, compact_documents, load_corpus
from .experiment import VARIANTS, plan, run
from .index import build_index, Retriever
from .metrics import report
from .model import MeteredModel
from .storage import inside, read_json, read_rows, write_json


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace', type=Path, default=Path.cwd())
    sub = p.add_subparsers(dest='command', required=True)
    b = sub.add_parser('prepare-benchmark')
    b.add_argument('--source', required=True)
    b.add_argument('--output', required=True)
    b.add_argument('--download', action='store_true')
    b.add_argument('--count', type=int, default=200)
    b.add_argument('--dev-count', type=int, default=40)
    b.add_argument('--seed', type=int, default=20261130)
    b.add_argument('--legal-units', help='Pinned compact legal_units.json resolving upstream context filename pointers')
    c = sub.add_parser('prepare-corpus')
    inputs = c.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--documents')
    inputs.add_argument('--compact-release')
    c.add_argument('--case-list')
    c.add_argument('--matter-groups', help='JSON object case_id -> reviewed matter_group_id')
    c.add_argument('--split-manifest', help='JSON excluded_case_ids/excluded_group_ids')
    c.add_argument('--output', required=True)
    c.add_argument('--chunk-size', type=int, default=1800)
    c.add_argument('--overlap', type=int, default=200)
    i = sub.add_parser('build-index')
    i.add_argument('--corpus', required=True)
    i.add_argument('--output', required=True)
    i.add_argument('--embedding-model')
    i.add_argument('--embedding-revision')
    i.add_argument('--onnx-model',help='Pinned local ONNX model directory; never downloads automatically')
    i.add_argument('--embedding-cache',default='data/embeddings/bge-m3-local')
    i.add_argument('--embedding-workers',type=int,default=4)
    g = sub.add_parser('bind-project-graph')
    g.add_argument('--graph', required=True)
    g.add_argument('--corpus', required=True)
    g.add_argument('--source-map', required=True, help='JSON object graph source_id -> corpus source_id')
    g.add_argument('--output', required=True)
    for name in ('plan', 'run'):
        a = sub.add_parser(name)
        a.add_argument('--corpus', required=True)
        a.add_argument('--index', required=True)
        a.add_argument('--benchmark', required=True)
        a.add_argument('--split', choices=['dev', 'test'], default='test')
        a.add_argument('--variants', nargs='+', choices=VARIANTS, default=list(VARIANTS))
        a.add_argument('--project-graph')
        a.add_argument('--mode', choices=['retrieval', 'generate'], default='retrieval')
        a.add_argument('--top-k', type=int, default=5)
        a.add_argument('--max-context-chars', type=int, default=10000)
        a.add_argument('--embedding-model')
        a.add_argument('--embedding-revision')
        a.add_argument('--onnx-model')
        a.add_argument('--embedding-cache',default='data/embeddings/bge-m3-local')
        a.add_argument('--embedding-workers',type=int,default=4)
        a.add_argument('--remote-model-config')
        a.add_argument('--credentials-file')
        a.add_argument('--allow-paid-api', action='store_true')
        a.add_argument('--local-model')
        a.add_argument('--local-model-revision')
        a.add_argument('--pilot-token-limit', type=int, default=2000000)
        a.add_argument('--shared-ledger', default='data/runs/kb-autonomous-v001/token-ledger.sqlite3')
        a.add_argument('--shared-token-limit', type=int, default=60000000)
        a.add_argument('--output', required=name == 'run')
    r = sub.add_parser('report')
    r.add_argument('--run', required=True)
    e = sub.add_parser('prepare-extractions')
    e.add_argument('--source-workspace', default='.')
    e.add_argument('--run', action='append', required=True, help='Run folder relative to source workspace; repeatable')
    e.add_argument('--matter-groups', required=True)
    e.add_argument('--split-manifest')
    e.add_argument('--output', required=True)
    args = p.parse_args(argv)
    root = args.workspace.resolve()
    path = lambda value: inside(root, value)
    def embedding():
        if args.onnx_model:
            if args.embedding_model or args.embedding_revision:raise ValueError('Choose ONNX or Ollama embedding settings')
            from ..onnx_embedding import OnnxBgeEmbedding
            return OnnxBgeEmbedding(path(args.onnx_model),path(args.embedding_cache),workers=args.embedding_workers)
        model, revision = args.embedding_model, args.embedding_revision
        if bool(model) != bool(revision):
            raise ValueError('Both embedding model and pinned revision are required')
        return OllamaEmbedding(model, revision) if model else None
    if args.command == 'prepare-benchmark':
        if args.download:
            benchmark.download_source(path(args.source))
        result = benchmark.prepare(path(args.source), path(args.output), count=args.count,
                                   dev_count=args.dev_count, seed=args.seed,
                                   legal_units=path(args.legal_units) if args.legal_units else None)
    elif args.command == 'prepare-corpus':
        metadata = {}
        if args.documents:
            docs = read_rows(path(args.documents))
        else:
            ids = path(args.case_list).read_text().splitlines() if args.case_list else []
            groups = read_json(path(args.matter_groups)) if args.matter_groups else {}
            docs = []
            for d in compact_documents(path(args.compact_release), case_ids=ids):
                if d['kind'] == 'case':
                    if d['case_id'] not in groups:
                        raise ValueError('Missing case matter-group mapping')
                    d['matter_group_id'] = groups[d['case_id']]
                docs.append(d)
            metadata['compact_release'] = args.compact_release
        split = read_json(path(args.split_manifest)) if args.split_manifest else {}
        result = build_corpus(docs, path(args.output), size=args.chunk_size, overlap=args.overlap,
            excluded_case_ids=split.get('excluded_case_ids', []),
            excluded_group_ids=split.get('excluded_group_ids', []), metadata=metadata)
    elif args.command == 'build-index':
        result = dict(index_id=build_index(path(args.corpus), path(args.output), embedding=embedding()))
    elif args.command == 'bind-project-graph':
        result = bind_graph(path(args.graph), path(args.corpus), path(args.source_map), path(args.output))
    elif args.command == 'prepare-extractions':
        from .extractions import prepare_extractions
        split = read_json(path(args.split_manifest)) if args.split_manifest else {}
        result = prepare_extractions(path(args.source_workspace), args.run, path(args.output),
            matter_groups=read_json(path(args.matter_groups)), excluded_case_ids=split.get('excluded_case_ids', []),
            excluded_group_ids=split.get('excluded_group_ids', []))
    elif args.command == 'report':
        out = path(args.run)
        result = report([read_json(p) for p in sorted((out / 'results').glob('*.json'))])
        manifest = read_json(out / 'manifest.json')
        previous = read_json(out / 'report.json') if (out / 'report.json').exists() else {}
        result.update(experiment_id=manifest['experiment_id'],
            expected_rows=len(manifest['variants']) * manifest['questions'],
            status=previous.get('status', 'report_only'), stop_reason=previous.get('stop_reason'))
        write_json(out / 'report.json', result)
    else:
        embed = embedding()
        retriever = Retriever(path(args.corpus), path(args.index), embedding=embed)
        graph = GraphSnapshot.load(path(args.project_graph)) if args.project_graph else None
        if args.remote_model_config and args.local_model:
            raise ValueError('Choose one generation backend')
        if args.mode == 'retrieval' and (args.remote_model_config or args.local_model or args.allow_paid_api):
            raise ValueError('Retrieval mode never calls a generation backend')
        if args.credentials_file and not args.remote_model_config:
            raise ValueError('Credentials require a remote model profile')
        profile = read_remote_profile(root, args.remote_model_config) if args.remote_model_config else None
        model_identity = {k: profile.get(k) for k in ('model_id', 'revision', 'max_output_tokens', 'max_input_bytes',
            'output_limit_parameter', 'stream', 'connection_family')} if profile else (
                dict(model_id=args.local_model, revision=args.local_model_revision) if args.local_model else None)
        settings = dict(split=args.split, variants=args.variants, graph=graph,
                        mode=args.mode, top_k=args.top_k, max_context_chars=args.max_context_chars)
        if args.command == 'plan':
            result, _ = plan(retriever, path(args.benchmark), model_identity=model_identity, **settings)
        else:
            model, context = None, nullcontext()
            if args.mode == 'generate':
                if args.remote_model_config:
                    if not args.allow_paid_api:
                        raise ValueError('Remote generation requires --allow-paid-api')
                    shared = path(args.shared_ledger)
                    if not shared.exists():
                        raise ValueError('Existing shared ledger required; never silently create/reset total budget')
                    client = remote_model_from_profile(root, args.remote_model_config, allow_paid_api=True)
                    out = path(args.output)
                    model = MeteredModel(client, TokenLedger(shared, args.shared_token_limit),
                        TokenLedger(out / 'pilot-token-ledger.sqlite3', args.pilot_token_limit), out / 'model-calls')
                    context = configured_credentials(root, profile, args.credentials_file)
                elif args.local_model:
                    if not args.local_model_revision:
                        raise ValueError('Pin local model revision')
                    model = OllamaJsonModel(args.local_model, revision=args.local_model_revision)
                else:
                    raise ValueError('Generation backend required')
            with context:
                result = run(retriever, path(args.benchmark), path(args.output), model=model,
                             embedding=embed, **settings)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def bind_graph(graph_path, corpus_path, source_map_path, output):
    """Remap source IDs only after exact span/hash checks; never promote review flags."""
    from .storage import file_digest
    graph = GraphSnapshot.load(graph_path)
    manifest, documents, _ = load_corpus(corpus_path)
    sources = {d['source_id']: d for d in documents}
    mapping = read_json(source_map_path)
    value = graph.to_dict()
    def visit(obj):
        if isinstance(obj, dict):
            if 'source_id' in obj:
                old = obj['source_id']
                sid = mapping.get(old, old)
                if sid not in sources:
                    raise ValueError('Graph source missing from common corpus')
                obj['source_id'] = sid
                if {'start', 'end', 'quote'} <= set(obj):
                    d = sources[sid]
                    if not (type(obj['start']) is int and type(obj['end']) is int and
                            0 <= obj['start'] < obj['end'] <= len(d['text']) and
                            d['text'][obj['start']:obj['end']] == obj['quote'] and
                            obj.get('text_sha256') == d['text_sha256']):
                        raise ValueError('Graph evidence does not match common corpus')
            for v in obj.values():
                visit(v)
        elif isinstance(obj, list):
            for v in obj:
                visit(v)
    visit(value['nodes'])
    visit(value['edges'])
    value['metadata'].update(corpus_snapshot=manifest['snapshot_id'],
                             original_graph_sha256=file_digest(graph_path))
    bound = GraphSnapshot(value['metadata'], value['nodes'], value['edges'])
    if Path(output).exists():
        raise FileExistsError('Do not overwrite a graph snapshot')
    bound.save(output)
    return dict(output=str(output), production_ready=bound.metadata.get('production_ready', False),
                counts=bound.validate(), corpus_snapshot=manifest['snapshot_id'])
