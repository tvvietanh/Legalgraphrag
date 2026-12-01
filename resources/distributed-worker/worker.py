"""Portable, assignment-pinned entry point for a single extraction worker."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import fcntl
import getpass
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tarfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))


def read(path):
    return json.loads(path.read_text())


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    with temp.open('w') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def verify(full=False):
    manifest = read(ROOT / 'assignment.json')
    for rel, expected in manifest['files'].items():
        path = (ROOT / rel).resolve()
        if not path.is_relative_to(ROOT) or sha(path) != expected:
            raise ValueError('Changed/missing package input: ' + rel)
    if full:
        for rel, expected in manifest['source_inventory'].items():
            path = (ROOT / rel).resolve()
            if not path.is_relative_to(ROOT) or sha(path) != expected:
                raise ValueError('Changed/missing source: ' + rel)
    scope = ROOT / 'data/runs/request-corpus-v001/scope-case-ids.txt'
    ids = scope.read_text().splitlines()
    if len(ids) != len(set(ids)) or len(ids) != manifest['assigned_cases']:
        raise ValueError('Assignment scope changed')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['verify', 'configure', 'plan', 'run', 'status', 'stop', 'export-results'])
    parser.add_argument('--credentials-file', type=Path,
                        help='Explicit JSON credential file to copy; key is never printed')
    parser.add_argument('--output', type=Path, help='Repository-local result archive path')
    args = parser.parse_args()
    assignment = verify(full=args.action == 'verify')
    spec = importlib.util.spec_from_file_location('portable_corpus', ROOT / 'scripts/run-request-corpus.py')
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    base = ROOT / 'data/runs/request-corpus-v001'
    config = read(ROOT / 'config/worker.json')
    ledger_path = ROOT / 'data/runs/kb-autonomous-v001/token-ledger.sqlite3'
    assigned_limit = assignment.get('effective_token_limit', assignment['fresh_token_limit'])
    if (type(config['token_limit']) is not int or config['token_limit'] != assigned_limit
            or type(config['wave_size']) is not int or not 1 <= config['wave_size'] <= 20
            or config['delay_seconds'] != 2):
        raise ValueError('Worker allocation/settings changed; create an explicit new allocation')
    maximum=config.get('max_cases')
    scheduling=config.get('scheduling','waves')
    if scheduling not in ('waves','rolling'):raise ValueError('Invalid scheduling policy')
    if maximum is not None and (type(maximum) is not int or maximum<1 or maximum>assignment['assigned_cases']):
        raise ValueError('Invalid worker case limit')
    if args.action == 'verify':
        print(json.dumps({'verified': True, 'worker': assignment['worker'],
                          'assigned_cases': assignment['assigned_cases'], 'api_called': False}, indent=2))
        return 0
    if args.action == 'configure':
        with ExitStack() as stack:
            for lp in (base / 'driver.lock', ROOT / 'data/runs/kb-extraction-500-v001/runner.lock'):
                lock = stack.enter_context(lp.open('a'))
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.credentials_file:
                values = read(args.credentials_file.resolve())
            else:
                values = {'base_url': config['base_url'], 'api_key': getpass.getpass('API key (hidden): ')}
            if set(values) != {'base_url', 'api_key'} or values['base_url'] != config['base_url']:
                raise ValueError('Keep the assigned base URL and credential JSON schema')
            if not isinstance(values['api_key'], str) or len(values['api_key']) < 20 or any(c.isspace() for c in values['api_key']):
                raise ValueError('Invalid API key')
            credential = ROOT / 'Others/config/xai247.credentials.local.json'
            credential.parent.mkdir(parents=True, exist_ok=True)
            temporary = credential.with_suffix('.secret-tmp')
            with temporary.open('w') as f:
                os.chmod(temporary, 0o600)
                json.dump(values, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, credential)
            # Existing ledger is retained exactly when changing keys.
            driver.runner.TokenLedger(ledger_path, limit=config['token_limit'])
            save(ROOT / 'data/configured.json', {'worker': assignment['worker'],
                'configured_at': datetime.now(timezone.utc).isoformat(), 'token_limit': config['token_limit'],
                'base_url_unchanged': True, 'key_recorded_in_receipt': False})
        print('Credentials configured locally. Budget/checkpoint preserved. No API called.')
        return 0
    if args.action == 'stop':
        save(base / 'stop-requested.json', {'reason': 'portable_worker_operator_stop',
             'requested_at': datetime.now(timezone.utc).isoformat()})
        print('Stop requested. Current in-flight requests will finish before exit.')
        return 0
    if args.action == 'export-results':
        if driver.lock_active(base / 'driver.lock'):
            raise ValueError('Stop and drain worker before exporting results')
        target = (ROOT / (args.output or Path('results-' + assignment['worker'] + '.tar.gz'))).resolve()
        if not target.is_relative_to(ROOT) or target.exists():
            raise ValueError('Use a new archive path inside this worker folder')
        with tarfile.open(target, 'w:gz') as archive:
            archive.add(ROOT / 'assignment.json', arcname='assignment.json')
            archive.add(ROOT / 'data/runs', arcname='data/runs')
        print(json.dumps({'archive': str(target), 'sha256': sha(target), 'credentials_included': False}))
        return 0
    if not ledger_path.exists():
        print(json.dumps({'status': 'requires_configure', 'worker': assignment['worker'],
            'assigned_cases': assignment['assigned_cases'], 'token_limit': config['token_limit'],
            'run_next': 'bash run.sh configure', 'api_called': False}, indent=2))
        return 2 if args.action == 'run' else 0
    if args.action == 'run':
        if not (ROOT / 'Others/config/xai247.credentials.local.json').exists():
            raise ValueError('Run configure first')
        # "run" explicitly resumes this worker's own operator stop, never another stop reason.
        marker = base / 'stop-requested.json'
        if marker.exists() and read(marker).get('reason') == 'portable_worker_operator_stop':
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            marker.rename(base / ('resumed-stop-' + stamp + '.json'))
    action = 'plan' if args.action == 'plan' else args.action
    ns = argparse.Namespace(workspace=ROOT, name='request-corpus-v001', chunk_size=500,
                            wave_size=config['wave_size'], scheduling=scheduling, max_cases=maximum, total_token_limit=None, action=action)
    return driver.execute(ns)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print('Interrupted. Keep the folder/checkpoints and rerun the same command.', file=sys.stderr)
        raise SystemExit(2)
    except Exception as exc:
        # Never echo exception messages that might contain credentials or source text.
        print('Worker stopped: ' + type(exc).__name__ + '; no automatic POST retry.', file=sys.stderr)
        raise SystemExit(2)
