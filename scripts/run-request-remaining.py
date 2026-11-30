"""Run only READY cases in an explicit prepared scope, with existing budget limits."""
import argparse
from datetime import datetime
import importlib.util
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('remaining_wave_runner',ROOT/'scripts/run-request-probe-1000.py')
wave=importlib.util.module_from_spec(spec);spec.loader.exec_module(wave)


def scope_status(workspace,output_dir):
    run_dir=wave.inside(workspace,output_dir);manifest=wave.common.read(run_dir/'input-cohort/manifest.json')
    scope=manifest.get('scope',{})
    for name,expected in [('requested-case-ids.txt',scope.get('pinned_case_list_sha256')),
                          ('input-blocked.jsonl',manifest.get('input_blocked_sha256'))]:
        if expected is None or wave.sha256(run_dir/'input-cohort'/name)!=expected:
            raise ValueError('Scope list or blocked-input inventory changed')
    summary=wave.common.read(run_dir/'summary.json') if (run_dir/'summary.json').exists() else {}
    processed=sum(r['status']!='requesting' for r in summary.get('rows',[]))
    return {**scope,'new_cases_processed':processed,'new_ready_cases_remaining':manifest['count']-processed,
        'all_ready_cases_attempted':processed>=manifest['count'],
        'requested_scope_fully_attempted':processed>=manifest['count'] and scope.get('blocked_cases_pending_later_work',0)==0,
        'shared_budget_limit_unchanged':True,'generation_called_by_scope_status':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--output-dir',default='data/runs/request-remaining-v001')
    parser.add_argument('--wave-size',type=int,default=5,choices=range(1,16))
    parser.add_argument('--delay-seconds',type=float,default=2)
    parser.add_argument('--timeout',type=float,default=300)
    parser.add_argument('--max-accounted-tokens',type=int,default=10000000,
                        help='Local run ceiling; NEVER raises the existing shared ledger limit')
    parser.add_argument('--stop-new-at',default='',help='Optional offset-aware cutoff; no old calendar cutoff by default')
    mode=parser.add_mutually_exclusive_group();mode.add_argument('--run',action='store_true');mode.add_argument('--status',action='store_true')
    args=parser.parse_args()
    if (not math.isfinite(args.delay_seconds) or args.delay_seconds<0 or not math.isfinite(args.timeout)
            or args.timeout<=0 or args.max_accounted_tokens<=0):parser.error('Invalid delay/timeout/budget')
    if args.stop_new_at:
        try:
            if datetime.fromisoformat(args.stop_new_at).utcoffset() is None:raise ValueError()
        except ValueError:parser.error('Cutoff requires timezone offset')
    try:
        # No mutation or network call here; coordinator enforces the shared cap.
        import json
        scope=scope_status(args.workspace.resolve(),args.output_dir)
        print(json.dumps({'scope_coverage':scope},ensure_ascii=False,indent=2),flush=True)
        return wave.execute(args)
    except BlockingIOError:print('Runner khác đang giữ lock; không gửi request.',file=sys.stderr);return 2
    except Exception as exc:print('Stopped: '+type(exc).__name__+'; no automatic request retry.',file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
