# Bounded case extraction

This workflow prepares construction candidates, not a benchmark or a legally
verified knowledge base. Canonical source text and compact case records remain
unchanged. New model results are sidecars keyed by case ID.

## Inputs and selection

`prepare-extraction-500.py` verifies the active compact release and scans case
shards. It retains a deterministic salted-hash candidate pool per shard and raw
facts-length band, then selects 500 eligible distinct narratives round-robin.
This balances engineering coverage, not offence prevalence. No trusted offence
taxonomy is available in the compact metadata. Identical normalized narratives
are deduplicated; different judgments from one proceeding may still remain.

`extraction_batch.narrative_region()` identifies a conservative contiguous
narrative before prosecution, trial arguments or disposition cues. It removes
recognized document headings and prosecution lead-ins. A mixed paragraph at
the earliest forbidden cue is excluded in full. Unclear/short inputs are
blocked; long inputs are not silently truncated. Rules can miss OCR-damaged
headings or omit relevant material, so leakage freedom is not certified.

`narrative_segments()` groups sentences/clauses with exact Unicode offsets,
paragraph IDs and adjacent segment links. Numeric punctuation without spaces
is not a split boundary. Oversized clauses are blocked. Each prebuilt request
contains structured text instructions, source segments and a JSON contract.
Source paths, hashes and excluded spans stay in local manifests.

## Requests and checkpoints

`run-extraction-500.py` checks source/request hashes, then runs one case per
request, sequentially, in batches of five. The initial five require an
assistant source-audit artifact before continuation. The model is
`gpt-6.1-sol`, provided through the existing OpenAI-compatible integration.
The shared 10M-token SQLite ledger is never reset. No critic, automatic
repair request, benchmark, upload, push or graph publication is included.

The client uses JSON-object response mode, not guaranteed strict schema
decoding. A requested completion limit is not assumed to be enforced by the
provider; valid actual usage is accounted. Invalid accounting, exhausted
budget or service failures stop the run. Uncertain requests retain their
ledger reservation and are never automatically resent.

Raw HTTP envelopes and model content are persisted locally before parsing,
including responses rejected by later accounting checks. Parsing, schema,
ID, exact-source and quality checks happen afterward. The first batch is
audited against its source without another paid LLM judge request.
Accidentally echoed credentials are redacted from retained responses.
Socket timeouts are not a guaranteed total request deadline.

The XAI247 profile and shell batch commands use application-scoped IPv4 and
SSE streaming with final usage requested. TLS hostname/certificate checks stay
enabled. The direct Python CLI opts in with `--stream`. Raw SSE is saved as
`raw-response.sse`; assembled content still follows the same JSON contract.
Stream completion and usage are mandatory; no automatic POST retry or model
fallback occurs. An ordinary JSON response to a streaming request is recorded
as a non-stream fallback without a second request.

Before each batch a bounded GET-only catalog check runs (up to three attempts,
1/2-second backoff, immediate stop on authentication/forbidden/rate-limit errors). This
does not certify generation readiness. A health-check failure pauses without
submitting a new case. Genuine POST errors still stop and preserve holds.
`--plan-resume` is read-only. Explicit `--resume-skip-uncertain` records which
uncertain IDs are excluded, preserves their ledger holds and skips already
attempted cases. Saved responses/usage require offline recovery first. The
first-batch audit records reviewed outputs and explicitly skipped uncertain
IDs separately. `--max-new-requests` bounds additional requests in a run.

## Classification

Processing states: `ready`, `response_received`, `parse_failed`,
`validation_failed`, `technical_pass`, `request_uncertain`. Preparation
exclusions use `input_blocked`. The persisted runner goes directly from
`requesting` to the final state; raw files record intermediate receipt.

Quality flags include `unsupported_literal`, `unknown_reference`,
`duplicate_feature`, `numeric_mismatch`, `possible_omission`,
`possible_leakage` and `identity_ambiguity`. Numeric matching is literal and
may flag harmless reformattings; omission checks cover selected monetary and
mass strings only. Duplicate checks catch normalized exact repetition, not
every paraphrase. Identity flags rely partly on model warnings. These are
triage heuristics, not exhaustive semantic validation.
`legal_role_unconfirmed` flags procedural roles without an explicit role cue
in the supplied narrative. Source-assessment cues also produce leakage flags.

`refine-extraction-inputs.py` can tighten boundaries for cases outside the
initial audit batch before they are submitted. It preserves previous materials,
keeps the selected case IDs, updates pinned request hashes and revalidates
source offsets. Unclear results become `input_blocked`, requiring no API call.

Unflagged technical passes route to `candidate_ready_for_trial_graph`;
flagged passes to `candidate_requires_review`; structural failures to
`quarantine`. All remain `verified=false`. None are automatically promoted to
an official graph. Failures and flagged candidates are collected at the end;
repair calls require a separate authorized scope.

## Local files and commands

Artifacts are under the workspace's `data/runs/kb-extraction-500-v001/`:
`manifest.json`, `selection.jsonl`, `inputs/`, `responses/`, `batches/`,
`checkpoint.json`, `summary.json` and `error-batch.json`. They are excluded
from Git. Read `README.md` inside that directory first.

From the workspace root, with code in `.worktrees/office-khang`:

```bash
.venv/bin/python .worktrees/office-khang/scripts/prepare-extraction-500.py --workspace "$PWD"
.venv/bin/python .worktrees/office-khang/scripts/run-extraction-500.py --workspace "$PWD"
```

Preparation refuses to overwrite an existing run. The second command is a
dry plan. Adding `--run --through 5` calls the first batch; `--through 500`
continues only after its source audit. Stopped/uncertain runs require explicit
reconciliation; the CLI will not bypass that state automatically.
The shell wrapper defaults to read-only `status`. Its `prepare`, `first` and
`continue` commands explicitly select the corresponding operations. A local
`stop-requested.json` pauses subsequent requests after the current one ends;
it never cancels an already billable request or releases its reservation.
`start` launches the SSE runner under nohup with workspace-local logs, and
`stop` requests a graceful stop after the current request. No OS service is
created. Check `runner_active` in status rather than trusting the PID file;
the runner lock prevents concurrent model workers. Start never clears a
stop request or bypasses an unresolved error checkpoint.
For isolated exec environments, use `start --foreground` within a managed
long-running exec session; detached children may be cleaned up when the
invocation ends. This mode tees output into the workspace log and propagates
worker failures. Verify the lock/checkpoint rather than a launch message.
