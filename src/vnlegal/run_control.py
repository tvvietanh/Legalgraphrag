"""Per-request overnight authorization checks; no scheduler or retry behavior."""
from datetime import datetime, timezone
from pathlib import Path
from .agents.remote_model import strict_json
from .token_budget import BudgetedModel, BudgetError


class ControlledModel(BudgetedModel):
    def __init__(self, client, ledger, directory, control):
        super().__init__(client, ledger, directory)
        self.control = Path(control).resolve()
        if ledger.path.resolve() != self.control / 'token-ledger.sqlite3':
            raise BudgetError('Only the run ledger is authorized')

    def generate_json(self, role, payload):
        approval = strict_json((self.control / 'authorization.json').read_bytes())
        checkpoint = strict_json((self.control / 'checkpoint.json').read_bytes())
        now = datetime.now(timezone.utc)
        if (self.control / 'STOP').exists():
            raise BudgetError('Run is stopped')
        if not (datetime.fromisoformat(approval['reset_resume']) <= now <
                datetime.fromisoformat(approval['deadline'])):
            raise BudgetError('Outside authorized execution window')
        if (approval['paid_api_token_limit'] != self.ledger.limit or
                self.model_id != approval['model_id'] or
                approval.get('warn_on_output_cap') is not True or
                self.client.warn_on_output_cap is not True or
                approval.get('batch_max_cases') != 5 or
                approval.get('commit_local_only') is not True or
                checkpoint.get('execution_authorized') is not True or
                checkpoint.get('benchmarks_run') is not False or
                checkpoint.get('main_merged') is not False):
            raise BudgetError('Authorization/checkpoint does not permit this request')
        return super().generate_json(role, payload)
