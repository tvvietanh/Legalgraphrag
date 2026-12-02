# Local criminal retrieval and source QA benchmark

This workflow implements six research configurations with a pinned local
generator. It does not change the existing LJP agents or their review gates.
Candidate graph structure proposes source text; it never certifies a legal
assertion. Every answer is assembled from short cited claims, with explicit
abstention when the supplied evidence is insufficient.

The expanded ViLegalExperts release is a local evaluation across upstream
train/dev/test splits. No model is fine-tuned on those examples. Upstream train
membership and prior exposure of the backbone remain visible in the report.
The original local dev set stays separate, and previously measured test
questions have their own reporting stratum. This is not the official upstream
test protocol or legally reviewed gold data.

## Running and recovery

The pipeline uses the restored public BGE-M3 INT8 model, a separately versioned
candidate corpus/index/graph and the existing local Qwen3:8B model digest.
The run also pins `data/models/local-qa-runtime.json`, including executable,
CUDA library inventory and the service memory/cache configuration.
The loopback Ollama service must already be running at port 11435 with cloud
disabled. The runner never invokes a remote model, extraction or a token ledger.
If that service is not already active, run `scripts/start-local-qa-service.ps1`
in its own managed foreground terminal. It checks the installed executable and
CUDA inventory against the receipt and disables model pruning and cloud use.
The launcher caps the backend prompt cache at 256 MiB so its default 8 GiB cache
does not compete with model memory during long runs. Operational adjustments
during dev are recorded separately in the run folder; model weights, sampling,
context size and KV data type stay pinned.

```powershell
.venv\Scripts\python.exe scripts/continue-kb-handoff.py run --reuse-retrieval-from data/runs/labor-a-benchmark-1200-v001
.venv\Scripts\python.exe scripts/continue-kb-handoff.py status
.venv\Scripts\python.exe scripts/continue-kb-handoff.py stop
.venv\Scripts\python.exe scripts/continue-kb-handoff.py resume
```

`--phase retrieval --split test` performs retrieval only; `--phase report`
rebuilds figures from saved results. `resume` skips completed records and checks
the frozen identity. Explicit resume archives the stop marker; uncertain local requests
are not repeated automatically. A new code hash, model, corpus or graph requires
a new run directory. Local requests and raw responses are persisted before
parsing. Requests exceeding the measured tokenizer budget fail explicitly.

When QA schemas change during dev, `--output <new-run> --reuse-retrieval-from
<completed-retrieval-run>` preserves the measurements without another embedding
inference. Reuse requires matching benchmark/corpus/index/graph and retrieval
bounds, checks every original span, exclusion, rank and metric, and records the
original record hashes. The new run reports inherited retrieval latency rather
than presenting it as a new measurement. Raw source records remain unchanged.

At temperature zero, an exactly identical query/role/payload/schema/model request
can replay its validated raw response across variants. The journal key excludes
the variant name, but includes every model input and the query scope. Reports
separate fresh generation/judge calls from replays; replay wall time is not fresh
inference latency. This avoids duplicate inference when pipelines converge to
exactly the same evidence and task, without copying an answer to different inputs.

The all-phase runner processes dev before test generation. The full dev run
must complete without request or evaluator errors before the test protocol is
frozen. A dev error stops further generation after saving the error and report.
Failed records remain visible instead of being silently retried.

## Metrics and interpretation

Retrieval reports Recall@1/3/5, MRR, nDCG@5 and complete evidence coverage on
deduplicated source ranks. Article and document qrels have separate denominators.
Pre-agent retrieval and the final context after agent selection are measured
separately. Incomplete upstream qrels do not establish that every unlabelled
source is irrelevant, so source precision is not presented as semantic precision.

Answer EM and token F1 are lexical proxies. The blind automatic evaluator
decomposes upstream reference answers and checks each generated claim against
the reference and retrieved evidence. It reports claim precision/recall/F1,
faithfulness, contradictions, citation support precision and coverage, and
unsupported premises. No claim receives legal or temporal correctness credit
without the required reviewed rubric and event data.

Citation support precision counts supporting claim/citation pairs over all
cited pairs; coverage counts claims supported by their cited set over all
generated claims. Empty answers do not receive perfect faithfulness. Model
judgments are `supported`, `contradicted` or `unknown`, with their raw evidence
retained. The judge shares the generator backbone: these are provisional model
estimates, not independent legal review or a measurement of hidden reasoning.

### Exact denominators

For each question, let `G` be its labelled sources and `R_k` the first `k`
distinct retrieved sources. Recall@k is `|G intersect R_k| / |G|`; MRR uses the
first labelled hit. Binary nDCG@5 discounts labelled hits by their rank. Complete
evidence coverage means all labelled sources occur in the supplied context; it
does not prove that the upstream labels include every legally necessary source.
Article and document questions are never pooled into the same retrieval mean.

Claim precision is supported generated claims over generated claims, measured
against the upstream reference. Claim recall is distinct matched reference
claims over extracted reference claims; F1 is their harmonic mean. Faithfulness
instead checks support from the supplied source text. Contradictions and
unsupported premises use generated claims as their denominator. These quantities
measure observable answer support and agreement, with model judgment error;
they do not establish legal validity or reveal a model's internal reasoning.

All means carry the number of observed scores. Errors and abstentions remain
separate statuses, and missing judgments are not replaced by perfect scores.
Paired bootstrap intervals use the same question IDs, 10,000 samples and seed
20261202; missing pairs are excluded and the paired sample size is reported.
Intervals describe sampled-question variation, not judge bias or uncertainty
about the validity of legal labels.

### Research references

- [Ragas, Es et al., arXiv:2309.15217v2](https://arxiv.org/abs/2309.15217v2)
  motivates separating retrieval context, faithfulness and answer quality.
- [ARES, Saad-Falcon et al., arXiv:2311.09476v2](https://arxiv.org/abs/2311.09476v2)
  evaluates separate RAG components and uses human annotations to address judge
  prediction error. This local workflow has not performed that calibration.
- [BEIR, Thakur et al., arXiv:2104.08663v4](https://arxiv.org/abs/2104.08663v4)
  provides broader context for comparing retrieval systems across settings.

These papers inform the design. The scores here are the repository's explicit
local metrics, not official Ragas, ARES or BEIR results or package executions.

### Legal review rubric (not yet executed)

A review receipt must identify the question, answer, source spans, reviewer and
decision. Use `supported`, `contradicted`, `unknown` or `not_applicable`, retaining
the reason and evidence. Do not convert a blank review to a pass.

| Dimension | Required evidence before a scored decision |
|---|---|
| Factual premises | Every material premise is in the question or cited source, with no invented case facts. |
| Rule-to-conclusion link | The cited rule and its conditions support the conclusion; relevant exceptions and conflicts are addressed. |
| Legal applicability | The rule's subject, scope and version apply to the stated situation, supported by reviewed legal metadata. |
| Temporal correctness | An explicit event date and reviewed effective-version evidence exist; otherwise keep the score unmeasured. |
| Abstention | The evidence supports answering, or the stated missing evidence justifies abstention. |

Reviewers should be blinded to variant names. Keep disagreements visible and
resolve them with an attributed receipt before changing review status. Human
scores are a separate evaluation layer; local model judgments do not fill it in.

Reports show failures, abstention, metric sample counts and local usage before
comparisons. Confidence intervals use 10,000 paired question bootstrap samples,
seed 20261202. Semantic comparisons exclude missing judgments and show the
paired sample size. No unweighted mixture of tasks or arbitrary combined
reasoning score is produced.

## Evidence and visual output

Artifacts stay under ignored `data/`: manifests, source audits, raw calls,
per-question results, JSON/CSV metrics and a Markdown report. Each report also
exports data-flow, six-configuration and evidence-check diagrams as Mermaid,
SVG and PNG, plus metric figures with sample counts. Existing source snapshots,
review decisions and active pointers are preserved.

Metric references: [RAGChecker](https://arxiv.org/abs/2408.08067),
[ALCE](https://aclanthology.org/2023.emnlp-main.398/) and
[RAGAS](https://aclanthology.org/2024.eacl-demo.16/).
