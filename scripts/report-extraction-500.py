"""Audit saved candidates offline. Never call an API or alter original artifacts."""
import argparse
from collections import Counter
from datetime import datetime,timezone
import json
from pathlib import Path
import sys
import unicodedata

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.datasets import inside,sha256
from vnlegal.extraction_batch import quality
from vnlegal.extraction_safety import quality_gate


def read(path):return json.loads(path.read_text())


def pointer(value,path):
    for part in path.strip('/').split('/'):
        part=part.replace('~1','/').replace('~0','~')
        value=value[int(part)] if isinstance(value,list) else value[part]
    return value


def normalized(text):return ' '.join(unicodedata.normalize('NFC',text).split())


def build_report(workspace):
    out=workspace/'data/runs/kb-extraction-500-v001';summary=read(out/'summary.json')
    selection={r['case_id']:r for r in map(json.loads,(out/'selection.jsonl').read_text().splitlines())}
    failures=Counter();literals=Counter();schema_rules=Counter();rechecked=Counter();mismatches=[]
    for row in summary['rows']:
        if row['status'] not in ('technical_pass','validation_failed','parse_failed'):continue
        folder=out/'responses'/row['case_id'].replace(':','-')
        saved=read(folder/'validation.json')
        if not (folder/'output.json').exists():continue
        value=read(folder/'output.json');entry=selection[row['case_id']]
        request=inside(workspace,entry['request']);mapping_path=request.parent/'source-map.json'
        if sha256(mapping_path)!=entry['source_map_sha256']:raise ValueError('Changed source map')
        mapping=read(mapping_path);source_path=inside(workspace,entry['source']['uri'])
        if sha256(source_path)!=entry['source']['sha256']:raise ValueError('Changed source')
        result=quality(value,mapping['bundle'],source_path.read_text(),row['case_id'])
        rechecked[result['status']]+=1
        if result['status']!=saved['status'] or result['flags']!=saved['flags']:mismatches.append(row['case_id'])
        segments={s['segment_id']:s['text'] for s in mapping['bundle']['segments']}
        for flag in result['flags']:
            if result['status']!='validation_failed':continue
            failures[flag['label']]+=1
            if flag['label']=='schema_error':schema_rules[flag.get('rule','unknown')]+=1
            if flag['label']!='unsupported_literal' or not flag.get('field'):continue
            literal=pointer(value,flag['field'])
            if not isinstance(literal,str):literals['non_string']+=1;continue
            cited=[segments[s] for s in flag.get('evidence_ids',[]) if s in segments]
            if any(normalized(literal) in normalized(text) for text in cited):
                category='whitespace_or_unicode_difference'
            elif any(literal in text for text in segments.values()):category='literal_exists_in_other_segment'
            else:category='literal_absent_from_all_segments'
            literals[category]+=1
    uncertain=[{'case_id':r['case_id'],'reason':r.get('error_reason'),
                'seconds':r.get('seconds'),'usage_received':bool(r.get('usage'))}
               for r in summary['rows'] if r['status']=='request_uncertain']
    usage=summary.get('reported_usage',{})
    return {'generated_at':datetime.now(timezone.utc).isoformat(),'generation_called':False,
        'summary_sha256':sha256(out/'summary.json'),'checkpoint_sha256':sha256(out/'checkpoint.json'),
        'status':summary['status'],'processed':len(summary['rows']),'counts':summary['counts'],
        'reported_usage':usage,'uncertain':uncertain,'quality_gate':quality_gate(summary['rows']),
        'offline_rechecked':dict(rechecked),'saved_validation_mismatches':mismatches,
        'failed_output_flag_occurrences':dict(failures),'schema_rule_occurrences':dict(schema_rules),
        'unsupported_literal_categories':dict(literals),
        'scope_note':'Technical audit only; literal absence does not establish factual falsehood. No source text copied.',
        'ledger_note':'Shared ledger includes other runs; cohort usage excludes unknown usage of uncertain requests.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    args=parser.parse_args();workspace=args.workspace.resolve();result=build_report(workspace)
    directory=workspace/'data/runs/kb-extraction-500-v001/safety-reports';directory.mkdir(exist_ok=True)
    path=directory/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    with path.open('x') as stream:json.dump(result,stream,ensure_ascii=False,indent=2);stream.write('\n')
    print(json.dumps({'report':str(path),**result},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
