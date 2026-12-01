"""Build the approved local KB handoff archives; never uploads or starts extraction."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.kb_release import freeze_new_passes,package_archive,verify_archive,REPO,PREFIX
from vnlegal.rag.storage import inside,read_json,write_json
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--workspace',type=Path,default=Path.cwd());p.add_argument('--source-commit',required=True)
a=p.parse_args();root=a.workspace.resolve();release=root/'data/releases/kb-handoff-20261201-v001'
if (release/'release-manifest.json').exists():raise FileExistsError('Release already packaged; use immutable manifest')
counts=freeze_new_passes(root,release,'data/kb/labor-a-new-pass-snapshot-20261201-v001')
current=[
 'data/kb/labor-a-pass-snapshot-20261201-v001','data/kb/labor-a-pass-preparation-20261201-v001',
 'data/kb/labor-a-kb-selection-20261201-v001','data/kb/labor-a-mapping-policy-20261201-v002',
 'data/kb/labor-a-common-corpus-20261201-v002','data/kb/labor-a-candidate-kb-20261201-v002',
 'data/kb/labor-a-kb-deferred-20261201-v002','data/kb/legal-article-contexts-20261201-v001',
 'data/kb/labor-a-kb.active.json','data/kb/labor-a-corpus.active.json',
 'data/kb/labor-a-kb-selection.active.json','data/kb/labor-a-mapping-policy.active.json',
 'data/benchmarks/vilegalexperts-200-v001/prepared-v002','data/benchmarks/vilegalexperts-200-v001/source',
 'data/staged/task-11-compact-rule-v002','data/manifests/task11-rule-candidate-active.json',
 'data/runs/labor-a-retrieval-dev40-tfidf-v002']
rule=read_json(root/'data/staged/task-11-compact-rule-v002/graph.json')
current+=list(rule['metadata']['source_registry'])
small_model=root/'data/models/bge-m3-xenova-int8-4de132583038'
bge=['data/embeddings/bge-m3-int8-corpus-v002','data/runs/labor-a-retrieval-dev40-bge-m3-int8-v001',
 'data/receipts/Xenova-bge-m3-public-model-metadata.json']
bge += [str(f.relative_to(root)) for f in small_model.iterdir() if f.is_file()]
artifacts={}
for name,paths in [('kb-current',current),('responses-new-pass',['data/kb/labor-a-new-pass-snapshot-20261201-v001']),('bge-resume',bge)]:
    print(json.dumps({'event':'packaging','artifact':name}),flush=True)
    entry=package_archive(root,paths,release/(name+'.tar.gz'))
    verify_archive(release/entry['path'],read_json(release/entry['inventory']))
    artifacts[name]=entry;print(json.dumps(entry),flush=True)
manifest=dict(schema_version='vnlegal.kb-handoff.v1',repo_id=REPO,prefix=PREFIX,source_commit=a.source_commit,
    counts=counts,artifacts=artifacts,extraction_stopped=True,semantic_stopped=True,production_ready=False,
    missing_assets=['Public pinned BGE ONNX weights: restore-bge-model.py downloads explicitly'],
    original_failed_and_deferred_files_deleted=False)
write_json(release/'release-manifest.json',manifest,exclusive=True)
print(json.dumps({'event':'package_complete','manifest':str(release/'release-manifest.json')}))
