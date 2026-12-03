# Source code and call flow

## Components

| Location | Responsibility |
| --- | --- |
| `src/vnlegal/normalize/` | Conservative text normalization and evidence offsets |
| `src/vnlegal/law_schema.py` | Legacy law-bundle validation using schemas/ |
| `src/vnlegal/task7_inputs.py` | Hash-pinned compact JSON reader and candidate bridge |
| `src/vnlegal/graph.py` | GraphSnapshot, explicit IDs, provenance and verified-state guards |
| `src/vnlegal/{fact_graph,ontology_graph,rule_graph,compact_rule_graph}.py` | Layer builders |
| `src/vnlegal/kb_snapshot.py` | Snapshot merging with compatible lineage |
| `src/vnlegal/agents/` | Query contracts, retrieval, audit, adjudication and model adapters |
| `src/vnlegal/construction_model.py` | Structured community-summary adapter |
| `src/vnlegal/enrichment_validation.py` | Schema, identity and source-span validation |
| `src/vnlegal/datasets.py` | Pinned dataset restoration without overwriting user edits |
| `scripts/` | Explicit CLI entry points; outputs stay in ignored data/ |
| `config/`, `schemas/`, `prompts/` | Templates and contracts; no real records or secrets |
| `tests/` | Offline synthetic fixtures and mocked model transports |

## Runtime sequence

`run-legal-agents.py` loads GraphSnapshot and LegalQuery, optionally configures
a model backend, then calls `pipeline.analyze()`. The pipeline invokes
`Researcher.retrieve()`, `Auditor.audit()`, and `Adjudicator.adjudicate()` in
order. The trace records query identity, evidence handoffs, model identity and
result status. Missing reviewed evidence must not be upgraded into a conclusion.

`build-task7-rule-graph.py` reads CompactRelease, calls the compact Rule builder,
writes a candidate snapshot and checks reconstructed article contexts against
source text. This is literal structure, not a validated legal checklist.
Other builders accept their own canonical inputs; compact Task7 JSON is not
interchangeable with every legacy JSONL builder input.

`download-dataset.py` plans offline unless --download is supplied. It restores
selected groups at a fixed HF commit and checks hashes; it does not construct
or certify the knowledge base. Restored source URIs are workspace-relative.

`audit-fact-pilot.py` calls `pilot_inputs.audit_inputs()` to check a pinned
review bundle against its canonical source. It makes no model calls and does
not approve leakage freedom or legal meaning. Its report contains offsets and
hashes, not source quotations.

`segmented_evidence.segment_passage()` builds source-pinned short segment IDs.
The model selects IDs; `materialize()` computes original Unicode offsets and
calls `validate_enrichment()`. Feature wire objects carry their own support IDs
to avoid missing parallel evidence indices. The canonical enrichment schema
stays unchanged. Short spans still require semantic review.

## Constraints

`prepare-fact-review.py` reads a local response-audit inventory, verifies source
and output hashes, and calls `extraction_batch.quality()` before selecting a
deterministic purposive sample. It writes an offline HTML review, Markdown and
JSON decision templates, a selection file and a hash manifest to a new local
directory. The HTML exports reviewer decisions without changing the corpus.
It makes no model calls and is not invoked by the runtime agent pipeline.
See the [first-ten review instructions](../drafts/p5-graph/fact-review-first10-v001.md)
for input paths, command and review limits.

Use an editable source checkout: law_schema resolves schema files relative to
the repository. Standalone wheel resource packaging is not validated. All three
KB layers still require their separate content-review and integration gates.
The remote-model flag is a technical guard, not an independent spending approval.
The Markdown adjudicator prompt is documentation, not automatically loaded by
the runtime adapters. No model installation or service startup occurs on import.

## Paired extraction experiments

`context_experiment.py` adds candidate context filtering, neighboring segment
links, actor/event/feature contracts and technical relation checks.
`compare-context-extraction.py` runs a bounded paired AB versus AB+critic
experiment using the existing token ledger. `summarize-context-experiment.py`
builds source-linked X/Y review and metrics; it never manufactures human
scores or a semantic winner from structural pass counts. These are experiment
sidecars and do not replace canonical case schemas or production KB gates.

## Bounded 500-case extraction

`prepare-extraction-500.py` selects and pins offline inputs from the compact
release. `extraction_batch.narrative_region()` cuts conservative narrative
boundaries; `narrative_segments()` keeps exact source offsets.
`format_experiment.material()` serializes the structured-text prompt.
`run-extraction-500.py` calls `BudgetedModel` through a raw-persisting adapter,
then parses JSON and calls `extraction_batch.quality()` for classification.
Source failures and model failures are separate; no automatic paid retry is
performed. See [bounded-case-extraction.md](bounded-case-extraction.md).

`ipv4_transport.py` provides application-scoped IPv4 HTTPS with normal host
verification. `remote_failures.py` supplies redacted diagnostic categories;
`api_health.py` performs bounded GET-only preflight checks.
`batch_recovery.py` validates explicit skip-uncertain resume plans and the
source-audit gate. `check-api-network.py` diagnoses DNS/TLS/catalog without
model generation or host-network configuration changes.
`sse_response.py` assembles bounded SSE content and preserves final usage;
stream interruption, missing usage or inconsistent identity is rejected.
Streaming transport does not change request fingerprints or authorize a retry.

## Current KB snapshot and handoff (2026-12-01)

Read [BANGIAO.md](../../BANGIAO.md) for current scope and pinned private data.
`pass_snapshot.py` freezes source/request/raw-response/output/validation in a
content-addressed store; `kb_final_check.py` and `kb_preparation.py` maintain
revalidation, pending review and provisional mapping without modifying sources.
`common_corpus.py`, `law_context.py`, `candidate_kb.py` build the candidate
corpus and layers. `onnx_embedding.py` provides pinned local BGE caching;
the dense dev driver is stopped and incomplete at handoff.
`kb_release.py` packages allowlisted regular files, checks credentials patterns,
verifies archive and per-file hashes, and restores without paid calls or starting
workers. Scripts `restore-kb-release.py`, `verify-kb-handoff.py` provide portable
restore and real-data dev40 reproduction; `restore-bge-model.py` explicitly
fetches pinned public weights only when invoked. No candidate graph is promoted
by restoring it; legal review gates remain in effect.

## Local continuation and research benchmark (2026-12-02)

`handoff_continue.py` applies the frozen validator and conservative metadata
policy to the additional pass snapshot. `benchmark_sources.py` prepares the
versioned 1,200-question local criminal evaluation with split/exposure provenance.
`research_qa.py` supplies source-only QA, exact local-call journals and bounded
schemas; `research_metrics.py` separates retrieval, reference agreement and
source support. `research_reuse.py` validates inherited retrieval measurements.
`research_benchmark.py` controls dev-before-test generation, while
`benchmark_figures.py` creates the standalone diagrams and result plots.
Use `scripts/continue-kb-handoff.py` and the
[local benchmark protocol](criminal-research-benchmark.md). Current measured
progress is in `BANGIAO.md`; the dated section above records the original handoff.

## Rented GPU benchmark

`scripts/analyze-rental-benchmark.py` audits saved artifacts and produces offline
comparison tables, raw token accounting, paired-CI figures and a preserved Judge
error package. It does not import an inference runtime or contact a model service.

`scripts/score-saved-rag-metrics.py` adds retrieval Precision/F1, validates saved
MRR/Recall, and computes accent-preserving ROUGE-L and exact-match adapted METEOR
from existing records only. Arithmetic lives in `vnlegal.saved_metrics`; install
the optional `offline-metrics` dependencies to reproduce it. Reports require a
new output directory and retain input hashes, per-query scores and paired CIs.

- `src/vnlegal/rental_benchmark.py`: guarded remote inference, immutable journals, Dev gate, deadlines and optional extension.
- `src/vnlegal/rental_report.py`: metric figures and blinded manual-review export.
- `scripts/prepare-rental-benchmark.py`: inference-free primary and extension dataset freezes.
- `scripts/run-rental-benchmark.py`: rented-host entrypoint; rejects personal-host inference.
- `scripts/monitor-rental-benchmark.py`: SSH delta backups and verified heartbeat, no inference.
- `config/benchmark-gpu-6h-v001.json`: three-system Qwen3:4B/BGE-M3 protocol.
- `tests/test_rental_benchmark.py`: synthetic safety, replay and report regression tests.
- [Execution protocol](rented-gpu-benchmark.md).
