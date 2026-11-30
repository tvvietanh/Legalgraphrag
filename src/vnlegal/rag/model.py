"""Replay verified completed calls and meter pilot calls against two token ledgers."""
import json
from pathlib import Path
from ..token_budget import TokenLedger, BudgetedModel, BudgetError
from ..extraction_safety import request_reservation
from .storage import file_digest, read_json, write_json


class MeteredModel:
    def __init__(self, client, shared_ledger, pilot_ledger, directory):
        self.client, self.shared, self.pilot = client, shared_ledger, pilot_ledger
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.model_id, self.revision = client.model_id, client.revision
        self.is_test_double = getattr(client, 'is_test_double', False)
        self.context = {}
        self.calls = 0
        self.tokens = 0
        self.identity = {k: getattr(client, k, None) for k in ('model_id', 'revision',
            'max_output_tokens', 'max_input_bytes', 'output_limit_parameter', 'stream', 'connection_family')}

    def generate_json(self, role, payload):
        payload = dict(payload, experiment_context=self.context)
        identity = dict(role=role, model=self.model_id, revision=self.revision,
                        payload=payload, output_cap=self.client.max_output_tokens)
        parameter = getattr(self.client, 'output_limit_parameter', 'max_completion_tokens')
        if parameter != 'max_completion_tokens':
            identity['output_limit_parameter'] = parameter
        import hashlib
        identifier = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True,
                                               allow_nan=False).encode()).hexdigest()
        path = self.directory / (identifier + '.json')
        if path.exists():
            saved = read_json(path)
            if saved.get('request_id') != identifier or saved.get('model_id') != self.model_id or saved.get('revision') != self.revision:
                raise BudgetError('Cached call identity mismatch')
            # Cache is written only after successful provider parsing by BudgetedModel.
            for ledger in (self.shared, self.pilot):
                state = ledger.request_status(identifier)
                if not state:
                    raise BudgetError('Cache has no accounting history')
                ledger.reconcile_saved_response(identifier, saved.get('usage'), file_digest(path))
            return saved['response']
        amount = request_reservation(role, payload, self.client.max_output_tokens)
        self.pilot.reserve(identifier, role, amount)
        before = len(self.client.usage)
        before_calls = self.client.calls_started
        try:
            result = BudgetedModel(self.client, self.shared, self.directory).generate_json(role, payload)
        except Exception:
            shared_state = self.shared.request_status(identifier)
            if shared_state is None:
                # Shared admission failed before a POST; release only our pilot reservation.
                self.pilot.settle(identifier, dict(prompt_tokens=0, completion_tokens=0, total_tokens=0), success=True)
            else:
                usage = self.client.usage[-1] if len(self.client.usage) > before else None
                self.pilot.settle(identifier, usage, success=False)
            write_json(self.directory / (identifier + '.raw.json'),
                       dict(content=getattr(self.client, 'last_response_content', None),
                            envelope=getattr(self.client, 'last_response_envelope', None)), exclusive=True)
            raise
        else:
            usage = self.client.usage[-1] if len(self.client.usage) > before else None
            self.pilot.settle(identifier, usage, success=True)
            write_json(self.directory / (identifier + '.raw.json'),
                       dict(content=getattr(self.client, 'last_response_content', None),
                            envelope=getattr(self.client, 'last_response_envelope', None)), exclusive=True)
        finally:
            self.calls += self.client.calls_started - before_calls
            state = self.pilot.request_status(identifier)
            self.tokens += state['charged'] if state else 0
        return result
