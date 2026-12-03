"""Run only on the verified rented GPU; local calls fail before model loading."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from vnlegal.rental_benchmark import run

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config',type=Path,default=ROOT/'config/benchmark-gpu-6h-v001.json')
    p.add_argument('--host-receipt',type=Path,required=True)
    p.add_argument('--phase',choices=['smoke','dev','test','all'],default='smoke')
    p.add_argument('--deadline-utc',help='Actual rental end, ISO8601 with Z or UTC offset')
    p.add_argument('--heartbeat',type=Path)
    p.add_argument('--output')
    a=p.parse_args()
    print(json.dumps(run(ROOT,a.config,a.host_receipt,phase=a.phase,deadline=a.deadline_utc,
        heartbeat=a.heartbeat,output=a.output),ensure_ascii=True))
