"""Collect responses or a fixed case sample, preserving failed case requests.

Default invocation is an offline plan. --run explicitly enables paid generation.
Original cohort checkpoints are never edited. Shared request IDs/ledger prevent
resending completed, failed or interrupted requests across both runners.
"""
import argparse
from collections import Counter
from contextlib import ExitStack, closing
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
from pathlib import Path
import signal
import sqlite3
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from vnlegal.agents.remote_model import OpenAICompatibleJsonModel, RemoteModelError, configured_credentials, strict_json
from vnlegal.datasets import inside, sha256
from vnlegal.extraction_batch import quality
from vnlegal.extraction_safety import request_reservation
from vnlegal.token_budget import BudgetedModel, TokenLedger

OUTPUT_CAP = 4096


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return strict_json(path.read_bytes())


def dump(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


def fingerprint(model, request):
    payload = {'content': request['content'], 'output_format': 'json'}
    identity = {'role': request['role'], 'model': model, 'revision': None,
                'payload': payload, 'output_cap': OUTPUT_CAP}
    identifier = hashlib.sha256(json.dumps(identity, ensure_ascii=False,
                                            sort_keys=True, allow_nan=False).encode()).hexdigest()
    return identifier, payload, request_reservation(request['role'], payload, OUTPUT_CAP)


def ledger_snapshot(path, *, attempts=3, timeout_seconds=5, sleep=time.sleep):
    if type(attempts) is not int or attempts<1:raise ValueError('Positive snapshot attempt count required')
    if not path.exists():
        raise ValueError('Shared ledger missing; use the prepared cohort ledger')
    for attempt in range(attempts):
        try:
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True,
                                        isolation_level=None,timeout=timeout_seconds)) as db:
                limit = db.execute('SELECT token_limit FROM settings WHERE id=1').fetchone()[0]
                rows = db.execute('SELECT id,charged,status FROM requests').fetchall()
            return limit, {identifier: {'charged': charged, 'status': status}
                           for identifier, charged, status in rows}
        except sqlite3.OperationalError as exc:
            code=getattr(exc,'sqlite_errorcode',None)
            if (not isinstance(code,int) or (code & 255) not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED)
                    or attempt+1>=attempts):raise
            # Retry only the read-only snapshot after closing the connection;
            # never retry reservations, settlements or a model POST here.
            sleep(.2*(2**attempt))


def source_inputs(workspace):
    source = workspace / 'data/runs/kb-extraction-500-v001'
    manifest = read(source / 'manifest.json')
    if sha256(source / 'selection.jsonl') != manifest['selection_sha256']:
        raise ValueError('Changed cohort selection')
    entries = [strict_json(line) for line in (source / 'selection.jsonl').read_text().splitlines()]
    if len(entries) != 500 or len({r['case_id'] for r in entries}) != 500:
        raise ValueError('Invalid source cohort')
    return source, manifest, entries


def available_inputs(workspace, source, manifest, entries, prior_rows, ledger_rows):
    old_rows = read(source / 'summary.json').get('rows', []) if (source / 'summary.json').exists() else []
    seen = {r['case_id'] for r in old_rows + prior_rows}
    result = []
    for entry in entries:
        if entry['status'] != 'ready' or entry['case_id'] in seen:
            continue
        path = inside(workspace, entry['request'])
        try:
            if sha256(path) != entry['request_sha256']:
                raise ValueError('Changed pinned request')
            identifier, _, reservation = fingerprint(manifest['model'], read(path))
        except (ValueError, KeyError, OSError):
            # Keep bad inputs in the loop so they are recorded and skipped,
            # rather than preventing all remaining cases from being processed.
            identifier = hashlib.sha256(('invalid-input:' + entry['case_id']).encode()).hexdigest()
            reservation = 0
        if identifier not in ledger_rows:
            result.append((entry, identifier, reservation))
    return result


class RecordingAdapter:
    """Persist partial wire/content and measure incoming wire gaps, excluding sleep."""
    def __init__(self, client, folder):
        self.client, self.folder = client, folder
        self.saved_wire = self.saved_content = ''
        self.started = time.monotonic()
        self.last_wire_at = None
        self.first_wire_seconds = None
        self.max_wire_gap_seconds = 0.0
        client.stream_observer = self.observe

    def __getattr__(self, name):
        return getattr(self.client, name)

    def observe(self, wire, content, chunks=None):
        now = time.monotonic()
        if len(wire) > len(self.saved_wire):
            if self.first_wire_seconds is None:
                self.first_wire_seconds = now - self.started
            if self.last_wire_at is not None:
                self.max_wire_gap_seconds = max(self.max_wire_gap_seconds, now - self.last_wire_at)
            self.last_wire_at = now
        for name, value, previous in [('raw-response.sse', wire, self.saved_wire),
                                      ('raw-content.txt', content, self.saved_content)]:
            if value.startswith(previous):
                with (self.folder / name).open('a') as stream:
                    stream.write(value[len(previous):])
            else:
                (self.folder / name).write_text(value)
        self.saved_wire, self.saved_content = wire, content

    def generate_json(self, role, payload):
        try:
            return {'raw_content': self.client.generate_raw(role, payload['content'], 'json')}
        finally:
            client = self.client
            if client.last_response_envelope is not None:
                name = 'raw-response.sse' if client.transport_metadata.get('wire_format') == 'sse' else 'raw-response.json'
                (self.folder / name).write_text(client.last_response_envelope)
            if isinstance(client.last_response_content, str):
                (self.folder / 'raw-content.txt').write_text(client.last_response_content)
            if client.last_http_error:
                dump(self.folder / 'http-error.json', client.last_http_error)
            if client.last_failure:
                dump(self.folder / 'transport-error.json', client.last_failure)

    def timing(self):
        return {'first_wire_seconds': round(self.first_wire_seconds, 3) if self.first_wire_seconds is not None else None,
                'max_observed_wire_gap_seconds': round(self.max_wire_gap_seconds, 3),
                'wire_idle_at_end_seconds': round(time.monotonic() - self.last_wire_at, 3)
                    if self.last_wire_at is not None else None}


def refresh(summary, ledger_rows):
    rows = summary['rows']
    summary['processed_cases'] = len(rows)
    summary['seed_cases'] = sum(r.get('sample_origin') == 'seed_probe' for r in rows)
    summary['new_cases'] = len(rows) - summary['seed_cases']
    summary['responses_received'] = sum(r.get('response_received', False) for r in rows)
    summary['post_attempts'] = sum(r.get('post_attempted', False) for r in rows)
    summary['counts'] = dict(Counter(r['status'] for r in rows))
    summary['accounted_tokens'] = sum(ledger_rows.get(r['request_id'], {}).get('charged', 0) for r in rows)
    summary['reported_usage'] = {key: sum(u[key] for r in rows for u in r.get('usage', []))
                                 for key in ('prompt_tokens', 'completion_tokens', 'total_tokens')}
    timings = [r['seconds'] for r in rows if r.get('response_received') and 'seconds' in r]
    summary['response_seconds'] = ({'mean': round(statistics.mean(timings), 3),
                                    'median': round(statistics.median(timings), 3),
                                    'min': min(timings), 'max': max(timings),
                                    'p90_nearest_rank': sorted(timings)[max(0, math.ceil(.9 * len(timings)) - 1)]}
                                   if timings else {})
    summary['quality_error_cases'] = [r['case_id'] for r in rows if r.get('response_received') and r['status'] != 'technical_pass']
    summary['request_error_cases'] = [r['case_id'] for r in rows if r['status'] == 'request_uncertain']
    summary['updated_at'] = utc_now()


def configuration(args, model, selection_hash):
    result = {'model': model, 'source_selection_sha256': selection_hash,
            'target_responses': args.target_responses, 'delay_seconds': args.delay_seconds,
            'timeout_seconds': args.timeout, 'max_accounted_tokens': args.max_accounted_tokens,
            'output_cap': OUTPUT_CAP, 'max_input_bytes': 50000,
            'stream': True, 'connection_family': 'ipv4', 'concurrency': 1,
            'automatic_post_retry': False,
            'response_definition': 'Complete transport with valid model and usage; JSON/schema quality does not affect count.'}
    if getattr(args, 'target_cases', None) is not None:
        result.pop('target_responses')
        result['target_cases'] = args.target_cases
        result['sampling_stop_rule'] = 'Fixed number of distinct cases, retaining failed requests and quality failures.'
    if getattr(args, 'seed_probe', None):
        result['seed_probe'] = args.seed_probe
    return result


def progress(summary, args):
    if getattr(args, 'target_cases', None) is not None:
        return len(summary['rows']), args.target_cases
    return summary.get('responses_received', 0), args.target_responses


def initial_summary(args, workspace, out, manifest, entries):
    result = {'status': 'prepared', 'started_at': utc_now(), 'rows': [],
              'configuration': configuration(args, manifest['model'], manifest['selection_sha256'])}
    seed_name = getattr(args, 'seed_probe', None)
    if not seed_name:
        return result
    seed = inside(workspace, seed_name)
    if seed == out or seed in out.parents or out in seed.parents:
        raise ValueError('Seed and destination must be separate directories')
    path = seed / 'summary.json'
    original = read(path)
    if original['status'] != 'completed' or any(r['status'] == 'requesting' for r in original['rows']):
        raise ValueError('Seed probe must be complete and reconciled')
    expected = result['configuration']
    for key in ('model', 'source_selection_sha256', 'delay_seconds', 'timeout_seconds',
                'output_cap', 'max_input_bytes', 'stream', 'connection_family', 'concurrency'):
        if original['configuration'].get(key) != expected[key]:
            raise ValueError('Seed transport or input configuration differs')
    rows = original['rows']
    if (len({r['case_id'] for r in rows}) != len(rows)
            or len({r['request_id'] for r in rows}) != len(rows)):
        raise ValueError('Seed contains duplicate cases or requests')
    target = args.target_cases if getattr(args, 'target_cases', None) is not None else args.target_responses
    if len(rows) > target:
        raise ValueError('Seed is larger than requested sample')
    by_case = {r['case_id']: r for r in entries}
    for row in rows:
        entry = by_case[row['case_id']]
        request_path = inside(workspace, entry['request'])
        if (sha256(request_path) != entry['request_sha256']
                or fingerprint(manifest['model'], read(request_path))[0] != row['request_id']):
            raise ValueError('Seed request differs from pinned input')
        folder = seed / 'responses' / row['request_id']
        if not (folder / 'metadata.json').exists() or not (folder / 'validation.json').exists():
            raise ValueError('Seed artifacts missing')
        if row.get('response_received') and not (folder / 'raw-content.txt').exists():
            raise ValueError('Seed response content missing')
        row['artifact_dir'] = str(folder.relative_to(workspace))
        row['sample_origin'] = 'seed_probe'
    result['rows'] = rows
    result['seed_provenance'] = {'summary_path': str(path.relative_to(workspace)),
        'summary_sha256': sha256(path), 'imported_cases': len(rows),
        'imported_responses': sum(r.get('response_received', False) for r in rows),
        'original_started_at': original.get('started_at'), 'original_finished_at': original.get('updated_at'),
        'original_artifacts_preserved': True}
    return result


def execute(args):
    workspace = args.workspace.resolve()
    source, manifest, entries = source_inputs(workspace)
    out = inside(workspace, args.output_dir)
    if out == source or source in out.parents:
        raise ValueError('Probe output must be separate from source cohort')
    summary_path = out / 'summary.json'
    summary = read(summary_path) if summary_path.exists() else initial_summary(args, workspace, out, manifest, entries)
    if not args.status and summary['configuration'] != configuration(args, manifest['model'], manifest['selection_sha256']):
        raise ValueError('Probe configuration changed; resume with the original arguments')
    ledger_path = inside(workspace, manifest['ledger'])
    limit, ledger_rows = ledger_snapshot(ledger_path)
    refresh(summary, ledger_rows)
    if args.status:
        active = False
        if (out / 'runner.lock').exists():
            with (out / 'runner.lock').open() as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    active = True
        print(json.dumps({**summary, 'rows': None, 'runner_active': active, 'generation_called': False}, ensure_ascii=False, indent=2))
        return 0
    available = available_inputs(workspace, source, manifest, entries, summary['rows'], ledger_rows)
    if not args.run:
        current, target = progress(summary, args)
        needed = max(0, target - current)
        print(json.dumps({'generation_called': False, 'configuration': summary['configuration'],
                          'responses_received': summary['responses_received'], 'eligible_unsent': len(available),
                          'processed_cases': len(summary['rows']), 'additional_cases_needed': needed,
                          'seed_provenance': summary.get('seed_provenance'),
                          'accounted_tokens_so_far': summary['accounted_tokens'],
                          'sample_budget_remaining': args.max_accounted_tokens - summary['accounted_tokens'],
                          'reservation_for_next_request': available[0][2] if available and needed else 0,
                          'estimated_total_accounted_at_observed_case_rate': round(summary['accounted_tokens'] *
                              (len(summary['rows']) + needed) / len(summary['rows'])) if summary['rows'] else None,
                          'reservation_note': 'Sum below is a worst-case hold if no usage is returned; successful requests settle their holds.',
                          'shared_remaining_tokens': limit - sum(r['charged'] for r in ledger_rows.values()),
                          'reservation_for_next_needed_inputs': sum(r[2] for r in available[:needed]),
                          'output_directory': str(out)}, ensure_ascii=False, indent=2))
        return 0
    out.mkdir(parents=True, exist_ok=True)
    (out / 'responses').mkdir(exist_ok=True)
    with ExitStack() as stack:
        # Same source lock as production runner: never overlap paid workers.
        for path in (source / 'runner.lock', out / 'runner.lock'):
            lock = stack.enter_context(path.open('a'))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Re-read after locking to handle two processes starting at the same time.
        summary = read(summary_path) if summary_path.exists() else initial_summary(args, workspace, out, manifest, entries)
        if summary['configuration'] != configuration(args, manifest['model'], manifest['selection_sha256']):
            raise ValueError('Probe configuration changed')
        ledger = TokenLedger(ledger_path, limit=limit)
        _, recovery_ledger_rows = ledger_snapshot(ledger_path)
        for row in summary['rows']:
            if row['status'] == 'requesting':
                row.update(status='request_uncertain', response_received=False,
                           post_attempted=row.get('post_attempted', False) or row['request_id'] in recovery_ledger_rows,
                           error_type='InterruptedAttempt', error_reason='Outcome unknown; never resend automatically')
                dump(out / 'responses' / row['request_id'] / 'metadata.json', row)
        def save(status):
            _, snapshot = ledger_snapshot(ledger_path)
            summary['status'] = status
            refresh(summary, snapshot)
            dump(summary_path, summary)
            dump(out / 'error-batch.json', {'request_errors': [r for r in summary['rows'] if r['status'] == 'request_uncertain'],
                'quality_errors': [r for r in summary['rows'] if r.get('response_received') and r['status'] != 'technical_pass'],
                'input_errors': [r for r in summary['rows'] if r['status'] == 'input_error'], 'resend_allowed': False})
        save('running')
        if progress(summary, args)[0] >= progress(summary, args)[1]:
            save('completed'); return 0
        stop = {'requested': False}
        def request_stop(signum, frame):
            stop['requested'] = True
        for signum in (signal.SIGINT, signal.SIGTERM):
            old = signal.signal(signum, request_stop)
            stack.callback(signal.signal, signum, old)
        stack.enter_context(configured_credentials(workspace, {}, 'Others/config/xai247.credentials.local.json'))
        _, ledger_rows = ledger_snapshot(ledger_path)
        available = available_inputs(workspace, source, manifest, entries, summary['rows'], ledger_rows)
        for entry, identifier, reservation in available:
            if stop['requested'] or (out / 'stop-requested.json').exists():
                save('operator_stopped'); return 2
            # Persist cooldown across restarts, excluding input-only failures.
            last = next((r for r in reversed(summary['rows']) if r.get('post_attempted')), None)
            if last:
                elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(last.get('finished_at', last['started_at']))).total_seconds()
                wait = max(0, args.delay_seconds - elapsed)
                retry_after = (last.get('failure_details') or {}).get('response_headers', {}).get('retry_after_seconds', 0)
                wait = max(wait, retry_after - elapsed)
                while wait > 0:
                    if stop['requested'] or (out / 'stop-requested.json').exists():
                        save('operator_stopped'); return 2
                    interval = min(1, wait); time.sleep(interval); wait -= interval
            if stop['requested'] or (out / 'stop-requested.json').exists():
                save('operator_stopped'); return 2
            row = {'case_id': entry['case_id'], 'request_id': identifier, 'status': 'requesting',
                   'started_at': utc_now(), 'response_received': False, 'post_attempted': False, 'usage': []}
            folder = out / 'responses' / identifier
            row['artifact_dir'] = str(folder.relative_to(workspace))
            row['sample_origin'] = 'new_probe'
            folder.mkdir(exist_ok=False)
            summary['rows'].append(row)
            try:
                request_path = inside(workspace, entry['request'])
                mapping_path = request_path.parent / 'source-map.json'
                source_path = inside(workspace, entry['source']['uri'])
                if (sha256(request_path) != entry['request_sha256'] or sha256(mapping_path) != entry['source_map_sha256']
                        or sha256(source_path) != entry['source']['sha256']):
                    raise ValueError('Changed pinned input')
                request = read(request_path); mapping = read(mapping_path); source_text = source_path.read_text()
                if fingerprint(manifest['model'], request)[0] != identifier:
                    raise ValueError('Changed request identity')
            except (ValueError, KeyError, OSError) as exc:
                row.update(status='input_error', error_type=type(exc).__name__, finished_at=utc_now())
                dump(folder / 'metadata.json', row); save('running')
                if progress(summary, args)[0] >= progress(summary, args)[1]:
                    save('completed'); return 0
                continue
            if summary['accounted_tokens'] + reservation > args.max_accounted_tokens or ledger.status()['remaining'] < reservation:
                # No POST and no ledger reservation yet: allow the case in a later run.
                summary['rows'].pop()
                folder.rmdir()
                save('budget_exhausted'); return 2
            _, payload, _ = fingerprint(manifest['model'], request)
            client = OpenAICompatibleJsonModel(manifest['model'], allow_paid_api=True, max_calls=1,
                max_input_bytes=50000, max_output_tokens=OUTPUT_CAP, timeout=args.timeout,
                warn_on_output_cap=True, connection_family='ipv4', stream=True)
            adapter = RecordingAdapter(client, folder)
            save('running')
            started = time.monotonic()
            try:
                value = BudgetedModel(adapter, ledger, workspace / 'data/runs/kb-autonomous-v001/responses').generate_json(request['role'], payload)
                row['response_received'] = True
            except OSError:
                # Transport wraps socket errors as RemoteModelError. An OSError
                # here can be a persistence failure: stop rather than lose logs.
                raise
            except Exception as exc:
                row.update(status='request_uncertain', error_type=type(exc).__name__,
                           failure_details=client.last_failure)
                if isinstance(exc, RemoteModelError):
                    row['error_reason'] = str(exc)
            finally:
                row.update(seconds=round(time.monotonic() - started, 3), finished_at=utc_now(),
                           post_attempted=bool(client.calls_started), usage=client.usage,
                           provider_metadata=client.response_metadata, transport=client.transport_metadata,
                           wire_timing=adapter.timing())
            if row['response_received']:
                try:
                    if client.response_metadata[-1]['finish_reason'] != 'stop':
                        row['status'] = 'incomplete_output'
                        validation = {'status': 'incomplete_output', 'flags': [], 'verified': False}
                    else:
                        parsed = strict_json(value['raw_content'])
                        dump(folder / 'output.json', parsed)
                        validation = quality(parsed, mapping['bundle'], source_text, entry['case_id'])
                        row['status'] = validation['status']
                    row['flags'] = sorted({f['label'] for f in validation.get('flags', [])})
                except OSError:
                    raise
                except Exception as exc:
                    row['status'] = 'parse_or_validation_error'
                    row['validation_error_type'] = type(exc).__name__
                    validation = {'status': row['status'], 'flags': [], 'verified': False,
                                  'error_type': type(exc).__name__}
            else:
                validation = {'status': row['status'], 'flags': [], 'verified': False}
            dump(folder / 'validation.json', validation)
            dump(folder / 'metadata.json', row)
            save('running')
            print(json.dumps({'case_id': row['case_id'], 'status': row['status'],
                'responses_received': summary['responses_received'], 'target': progress(summary, args)[1],
                'target_unit': 'cases' if getattr(args, 'target_cases', None) is not None else 'responses',
                'processed_cases': len(summary['rows']),
                'post_attempts': summary['post_attempts'], 'seconds': row['seconds'],
                'accounted_tokens': summary['accounted_tokens']}, ensure_ascii=False), flush=True)
            if progress(summary, args)[0] >= progress(summary, args)[1]:
                save('completed'); return 0
        save('input_exhausted'); return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--output-dir', default='data/runs/request-probe-50-v001')
    target = parser.add_mutually_exclusive_group()
    target.add_argument('--target-responses', type=int, default=50, choices=range(1, 51))
    target.add_argument('--target-cases', type=int, choices=range(1, 501))
    parser.add_argument('--seed-probe', help='Completed probe to retain without resending its cases')
    parser.add_argument('--delay-seconds', type=float, default=20)
    parser.add_argument('--timeout', type=float, default=300)
    parser.add_argument('--max-accounted-tokens', type=int, default=1500000)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--run', action='store_true')
    mode.add_argument('--status', action='store_true')
    args = parser.parse_args()
    if (not math.isfinite(args.delay_seconds) or args.delay_seconds < 0
            or not math.isfinite(args.timeout) or args.timeout <= 0 or args.max_accounted_tokens <= 0):
        parser.error('Delay must be finite/nonnegative; timeout and budget must be positive')
    try:
        return execute(args)
    except BlockingIOError:
        print('Runner khác đang giữ lock; không gửi thêm request.', file=sys.stderr); return 2
    except Exception as exc:
        # Never echo arbitrary exception text, URLs, credentials or case contents.
        print('Probe stopped: ' + type(exc).__name__ + '. Inspect local artifacts; no automatic retry.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
