"""Managed local six-system evaluation. Extraction and paid APIs are never invoked."""
import argparse
import json
from pathlib import Path
import sys

CODE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(CODE/'src'))
from vnlegal.file_lock import acquire, release
from vnlegal.rag.storage import read_json,write_json
from vnlegal.research_benchmark import run,prepare_inputs


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['prepare','run','resume','status','stop'])
    p.add_argument('--workspace',type=Path,default=CODE)
    p.add_argument('--output',type=Path,default=Path('data/runs/labor-a-benchmark-1200-v002'))
    p.add_argument('--phase',choices=['all','retrieval','generate','report'],default='all')
    p.add_argument('--split',choices=['dev','test'])
    p.add_argument('--reuse-retrieval-from',type=Path)
    a=p.parse_args();root=a.workspace.resolve();out=(root/a.output).resolve()
    if not out.is_relative_to(root):p.error('Output must stay inside workspace')
    out.mkdir(parents=True,exist_ok=True)
    if a.action=='stop':write_json(out/'stop-requested.json',dict(reason='operator_requested'));return
    if a.action=='prepare':
        with (out/'driver.lock').open('a') as lock:
            acquire(lock)
            try:prepare_inputs(root)
            finally:release(lock)
        return
    if a.action=='status':
        state=read_json(out/'driver-state.json') if (out/'driver-state.json').exists() else dict(status='not_started')
        with (out/'driver.lock').open('a') as lock:
            try:acquire(lock)
            except BlockingIOError:state['driver_active']=True
            else:release(lock);state['driver_active']=False
        state['saved_results']={s:len(list((out/s/'results').glob('*.json'))) for s in ('dev','test')}
        print(json.dumps(state,indent=2));return
    stop=out/'stop-requested.json'
    if stop.exists() and a.action != 'resume':
        raise SystemExit('Stop marker retained; use explicit resume to continue')
    run(root,out,phase=a.phase,split=a.split,resume=a.action=='resume',retrieval_from=a.reuse_retrieval_from)


if __name__=='__main__':main()
