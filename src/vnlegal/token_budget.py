"""Persistent, fail-closed request reservations across processes and restarts."""
import hashlib
import json
from pathlib import Path
import sqlite3
from contextlib import contextmanager
from threading import RLock
from datetime import datetime, timezone
from .extraction_safety import request_reservation


class BudgetError(RuntimeError):
    pass


class TokenLedger:
    def __init__(self, path, limit=10_000_000):
        if type(limit) is not int or limit < 1:
            raise ValueError('Positive token limit required')
        self.path = Path(path)
        self._connection_lock = RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, token_limit INTEGER)')
            db.execute('CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, role TEXT, reservation INTEGER, charged INTEGER, status TEXT, created TEXT)')
            db.execute('INSERT OR IGNORE INTO settings VALUES (1,?)', (limit,))
            if db.execute('SELECT token_limit FROM settings WHERE id=1').fetchone()[0] != limit:
                raise BudgetError('Budget limit changed; explicit reconciliation required')
        self.limit = limit

    @contextmanager
    def connect(self):
        # sqlite3.Connection.__exit__ commits/rolls back but does NOT close.
        # Keep transactions short and close deterministically; model/network
        # work is outside this lock, so request concurrency is unchanged.
        with self._connection_lock:
            db=sqlite3.connect(self.path, timeout=30, isolation_level='IMMEDIATE')
            try:
                with db:yield db
            finally:db.close()

    def request_status(self, identifier):
        with self.connect() as db:
            row=db.execute('SELECT reservation,charged,status FROM requests WHERE id=?',(identifier,)).fetchone()
        return dict(zip(('reservation','charged','status'),row)) if row else None

    def change_limit(self, new_limit, approval_reference):
        """Explicit cumulative limit update; never reset request/accounting rows."""
        if (type(new_limit) is not int or new_limit<1 or not isinstance(approval_reference,str)
                or not approval_reference.strip()):
            raise BudgetError('Positive total and explicit approval reference required')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current=db.execute('SELECT token_limit FROM settings WHERE id=1').fetchone()[0]
            if current!=self.limit:raise BudgetError('Concurrent budget change')
            if new_limit<current:raise BudgetError('This operation only increases the cumulative limit')
            if new_limit!=current:
                db.execute('CREATE TABLE IF NOT EXISTS budget_changes (created TEXT,old_limit INTEGER,new_limit INTEGER,approval_reference TEXT)')
                db.execute('INSERT INTO budget_changes VALUES (?,?,?,?)',
                    (datetime.now(timezone.utc).isoformat(),current,new_limit,approval_reference))
                db.execute('UPDATE settings SET token_limit=? WHERE id=1',(new_limit,))
        self.limit=new_limit
        return self.status()

    def reconcile_saved_response(self, identifier, usage, evidence_sha256):
        """Settle only an independently validated saved response; no model POST."""
        valid=(isinstance(usage,dict) and all(type(usage.get(k)) is int and usage[k]>=0
            for k in ('prompt_tokens','completion_tokens','total_tokens'))
            and usage['total_tokens']==usage['prompt_tokens']+usage['completion_tokens'])
        if (not valid or not isinstance(evidence_sha256,str) or len(evidence_sha256)!=64
                or any(c not in '0123456789abcdef' for c in evidence_sha256)):
            raise BudgetError('Valid saved usage and evidence hash required')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT charged,status FROM requests WHERE id=?',(identifier,)).fetchone()
            if not row:raise BudgetError('Missing ledger history; restore it before recovery')
            if row[1]=='succeeded':
                if row[0]!=usage['total_tokens']:raise BudgetError('Saved usage differs from settled accounting')
                return
            if row[1] not in ('reserved','uncertain'):raise BudgetError('Unsupported accounting state')
            db.execute('CREATE TABLE IF NOT EXISTS response_reconciliations (created TEXT,request_id TEXT,previous_status TEXT,previous_charge INTEGER,actual_charge INTEGER,evidence_sha256 TEXT)')
            db.execute('INSERT INTO response_reconciliations VALUES (?,?,?,?,?,?)',
                (datetime.now(timezone.utc).isoformat(),identifier,row[1],row[0],usage['total_tokens'],evidence_sha256))
            db.execute('UPDATE requests SET charged=?,status=? WHERE id=?',(usage['total_tokens'],'succeeded',identifier))

    def reserve(self, identifier, role, amount):
        if type(amount) is not int or amount < 1:
            raise ValueError('Positive reservation required')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM requests WHERE id=?', (identifier,)).fetchone():
                raise BudgetError('Request already attempted; inspect checkpoint before retry')
            used = db.execute('SELECT COALESCE(SUM(charged),0) FROM requests').fetchone()[0]
            if used + amount > self.limit:
                raise BudgetError('Insufficient remaining token reservation')
            db.execute('INSERT INTO requests VALUES (?,?,?,?,?,?)',
                       (identifier, role, amount, amount, 'reserved', datetime.now(timezone.utc).isoformat()))

    def settle(self, identifier, usage=None, success=False):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT reservation,status FROM requests WHERE id=?', (identifier,)).fetchone()
            if not row or row[1] != 'reserved':
                raise BudgetError('Request is not an open reservation')
            valid = (isinstance(usage, dict)
                and all(type(usage.get(k)) is int and usage[k] >= 0 for k in
                        ('prompt_tokens','completion_tokens','total_tokens'))
                and usage['total_tokens'] == usage['prompt_tokens'] + usage['completion_tokens'])
            charged = usage['total_tokens'] if valid else row[0]
            # Unknown outcomes retain the reservation; never retry them automatically.
            status = 'succeeded' if success and valid else 'uncertain'
            db.execute('UPDATE requests SET charged=?,status=? WHERE id=?', (charged, status, identifier))
            exceeded = charged > row[0]
        if exceeded:
            raise BudgetError('Provider usage exceeded conservative reservation; halt and reconcile')

    def status(self):
        with self.connect() as db:
            rows = db.execute('SELECT status,COUNT(*),SUM(charged) FROM requests GROUP BY status').fetchall()
        used = sum(row[2] for row in rows)
        return {'limit':self.limit,'accounted_tokens':used,'remaining':self.limit-used,
                'requests':{row[0]:row[1] for row in rows}}


class BudgetedModel:
    """Cache success before settlement; no duplicate request after uncertain failure."""
    def __init__(self, client, ledger, directory):
        self.client, self.ledger = client, ledger
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        for name in ('model_id','revision','is_test_double'):
            setattr(self, name, getattr(client, name, None))

    def generate_json(self, role, payload):
        identity={'role':role,'model':self.model_id,'revision':self.revision,
                  'payload':payload,'output_cap':self.client.max_output_tokens}
        parameter=getattr(self.client,'output_limit_parameter','max_completion_tokens')
        if parameter!='max_completion_tokens':identity['output_limit_parameter']=parameter
        # Keep historical IDs identical for the unchanged default transport.
        fingerprint=json.dumps(identity,ensure_ascii=False,sort_keys=True,allow_nan=False)
        identifier = hashlib.sha256(fingerprint.encode()).hexdigest()
        # Reserve UTF-8 payload bytes plus system/framing allowance and output cap.
        # This is conservative accounting, not a tokenizer or provider spending limit.
        reservation = request_reservation(role,payload,self.client.max_output_tokens)
        self.ledger.reserve(identifier, role, reservation)
        before = len(self.client.usage)
        try:
            result = self.client.generate_json(role, payload)
            usage = self.client.usage[-1] if len(self.client.usage) > before else None
            path = self.directory/(identifier+'.json')
            with path.open('x') as stream:
                json.dump({'request_id':identifier,'response':result,'usage':usage,
                           'response_metadata':getattr(self.client,'response_metadata',[]),
                           'transport':getattr(self.client,'transport_metadata',{}),
                           'model_id':self.model_id,'revision':self.revision},stream,ensure_ascii=False)
            self.ledger.settle(identifier, usage, success=True)
            return result
        except Exception as exc:
            failure = self.directory/(identifier+'.failure.json')
            with failure.open('x') as stream:
                json.dump({'request_id':identifier,'error_type':type(exc).__name__,
                           'failure_details':getattr(self.client,'last_failure',None),
                           'transport':getattr(self.client,'transport_metadata',{}),
                           'usage':self.client.usage[before:],
                           'response_metadata':getattr(self.client,'response_metadata',[])},stream)
            with self.ledger.connect() as db:
                state = db.execute('SELECT status FROM requests WHERE id=?',(identifier,)).fetchone()
            if state and state[0]=='reserved':
                # A transport exception may follow a billable request. Retain the full hold.
                self.ledger.settle(identifier)
            raise
