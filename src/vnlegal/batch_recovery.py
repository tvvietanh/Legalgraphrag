"""Explicit recovery plans which never discard or resend uncertain requests."""
import re


def resume_plan(summary,saved_responses=()):
    reason=summary.get('stop_reason','')
    transport=re.fullmatch(r'Remote generation rejected: (?:URLError(?:_\w+)?|TimeoutError|ConnectionResetError|HTTP_5\d\d|HTTP_429)',reason)
    if summary.get('status')!='stopped_requires_reconciliation' or not transport:
        raise ValueError('Only a recorded transport failure can use skip-uncertain recovery')
    uncertain=[r for r in summary['rows'] if r['status'] in ('request_uncertain','requesting')]
    if not uncertain:raise ValueError('No uncertain request to acknowledge')
    if any(r.get('usage') or r['case_id'] in saved_responses for r in uncertain):
        raise ValueError('A response/usage exists; recover it offline before resuming')
    return {'skip_case_ids':[r['case_id'] for r in uncertain],
            'preserve_ledger_holds':True,'resend_allowed':False,
            'completed_case_ids':[r['case_id'] for r in summary['rows']],
            'action':'Keep uncertain outcomes quarantined; submit only unattempted case IDs'}


def audit_covers_first_batch(audit,case_ids,rows):
    reviewed=audit.get('audited_case_ids',[]);skipped=audit.get('skipped_uncertain_case_ids',[])
    uncertain={r['case_id'] for r in rows if r['status']=='request_uncertain'}
    received={r['case_id'] for r in rows if r['status'] in ('technical_pass','validation_failed','parse_failed')}
    return (audit.get('status')=='passed_with_limitations' and len(set(reviewed))==len(reviewed)
        and len(set(skipped))==len(skipped) and not set(reviewed)&set(skipped)
        and set(skipped)<=uncertain and set(reviewed)<=received
        and set(reviewed)|set(skipped)==set(case_ids))
