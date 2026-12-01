"""Reassemble own-text article trees; preserve qrel IDs and exact source evidence."""
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
from .graph import GraphSnapshot
from .compact_rule_graph import article_context
from .rag.storage import inside,read_json,read_rows,write_json,write_rows,file_digest


def joined_articles(units):
    by_id={u['unit_id']:u for u in units}
    if len(by_id)!=len(units):raise ValueError('Duplicate law unit')
    children=defaultdict(list)
    for unit in units:
        if unit.get('parent_id'):
            if unit['parent_id'] not in by_id:raise ValueError('Missing law unit parent')
            parent=by_id[unit['parent_id']]
            if any(unit.get(k)!=parent.get(k) for k in ('document_id','snapshot_id','article')):
                raise ValueError('Cross-version article hierarchy')
            children[unit['parent_id']].append(unit)
    def text(unit,seen):
        if unit['unit_id'] in seen:raise ValueError('Cyclic law hierarchy')
        seen=seen|{unit['unit_id']}
        values=sorted(children[unit['unit_id']],key=lambda u:u.get('order',-1))
        if [u.get('order') for u in values]!=list(range(len(values))):raise ValueError('Ambiguous law sibling order')
        return unit['text']+''.join(text(u,seen) for u in values)
    return [dict(deepcopy(u),text=text(u,set()),text_layout='full_article_context') for u in units if u['type']=='article']


def restore_documents(root,law_directory,pointer,output):
    root=Path(root).resolve();law_directory=inside(root,law_directory);output=inside(root,output)
    if output.exists():raise FileExistsError('Use a new restored-law directory')
    lp=read_json(law_directory/'manifest.json')
    if file_digest(law_directory/'documents.jsonl')!=lp['files']['documents.jsonl']:raise ValueError('Changed prior law documents')
    pin=read_json(inside(root,pointer));graph_path=inside(root,pin['graph'])
    if file_digest(graph_path)!=pin['graph_sha256']:raise ValueError('Changed compact law graph')
    if file_digest(inside(root,pin['validation']))!=pin['validation_sha256']:raise ValueError('Changed compact law validation')
    graph=GraphSnapshot.load(graph_path)
    parent={e['target']:e['source'] for e in graph.edges.values() if e['type'] in ('HAS_CLAUSE','HAS_POINT')}
    sources={};result=[];extended=0;unit_count=0
    for d in read_rows(law_directory/'documents.jsonl'):
        unit_id=d['source_id'].removeprefix('compact:')
        context=article_context(graph,unit_id);refs=context['source_refs'];uri=refs[0]['source_id']
        if uri not in sources:
            source_path=inside(root,uri);expected=graph.metadata['source_registry'][uri]['sha256']
            if file_digest(source_path)!=expected:raise ValueError('Changed original law source')
            sources[uri]=source_path.read_bytes().decode('utf-8')
        begin=refs[0]['start'];end=begin
        for ref in refs:
            if ref['source_id']!=uri or ref['start']!=end:raise ValueError('Noncontiguous article evidence')
            end=ref['end']
        if sources[uri][begin:end]!=context['text']:raise ValueError('Full law context differs from original source')
        units=[]
        kinds={'LawArticleVersion':'article','LawClauseVersion':'clause','LawPointVersion':'point'}
        for identifier in context['unit_ids']:
            node=graph.get_node(identifier);prop=node['properties'];prov=node['provenance']
            if len(prov)!=1 or prov[0]['source_id']!=uri:raise ValueError('Ambiguous own-text span')
            a,b=prov[0]['start']-begin,prov[0]['end']-begin
            if context['text'][a:b]!=prop['text']:raise ValueError('Own-text unit mismatch')
            units.append(dict(unit_id=identifier,type=kinds[node['type']],parent_id=parent.get(identifier),
                own_start=a,own_end=b,start=a,end=b,clause=prop.get('clause_number'),point=prop.get('point_number')))
        for i,u in enumerate(units):
            if u['type']=='article':u['end']=len(context['text'])
            elif u['type']=='clause':
                u['end']=next((v['start'] for v in units[i+1:] if v['type'] in ('article','clause')),len(context['text']))
        root_own=graph.get_node(unit_id)['properties']['text']
        if d['text'] not in (root_own,context['text']):raise ValueError('Prior article source ID/text mismatch')
        extended+=len(d['text'])<len(context['text']);unit_count+=len(units)
        result.append(dict(d,text=context['text'],text_layout='full_article_context',legal_unit_spans=units,
            original_source_uri=uri,original_article_span=dict(start=begin,end=end),
            original_source_sha256=graph.metadata['source_registry'][uri]['sha256'],
            prior_own_text_sha256=d.get('text_sha256'),verified=False,temporal_status='unreviewed'))
        result[-1].pop('text_sha256',None)
    output.mkdir(parents=True);write_rows(output/'documents.jsonl',result)
    report=dict(documents=len(result),articles_extended_with_children=extended,legal_units=unit_count,
        original_source_files_checked=len(sources),all_article_contexts_match_original_source=True,
        source_ids_preserved=True,old_documents_unchanged=True,production_ready=False,api_called=False,
        compact_graph_sha256=pin['graph_sha256'],prior_documents_sha256=lp['files']['documents.jsonl'])
    write_json(output/'report.json',report,exclusive=True)
    write_json(output/'manifest.json',dict(schema_version='vnlegal.restored-law-context.v1',files={'documents.jsonl':file_digest(output/'documents.jsonl')},report=report),exclusive=True)
    return report
