# Six-hour rented GPU benchmark

The approved protocol compares Vector RAG, Naive Graph RAG and the candidate-source
QA adapter of LegalGraphRAG with Researcher, Auditor and Adjudicator enabled.
The reviewed legal-prediction pipeline and its production gates are unchanged.
Every generation and judgment uses the same pinned `qwen3:4b` digest with thinking
disabled. The frozen BGE-M3 INT8 index is reused; only query embeddings are computed.

## Data and preparation

`scripts/prepare-rental-benchmark.py prepare` performs no inference. It freezes a
new release: 40 fresh upstream Train Dev questions, 205 eligible upstream Test
questions and 95 fresh Train supplements. Selection is deterministic, stratified
by article/document qrel with seed 20261203. Historical Dev40 is excluded. Train
selection also excludes previously evaluated normalized questions and URLs.
The old datasets and runs are retained.

The 300-question set is a mixed research cohort, not the official upstream Test
score. Of its 205 Test examples, 204 were measured previously for retrieval or
baseline evaluation. Reports separate upstream Test and Train supplements.
Statutory evidence can overlap the reference answer; question/answer pairs are
not added to the retrieval KB. Upstream labels remain legally unreviewed.

`package` creates a private, hash-inventoried transfer archive under `data/`.
Public BGE weights may instead be downloaded directly on the rented host using
the pinned manifest hash, followed by validation of the complete inventory.
Credentials, datasets, receipts and outputs never belong in Git.

## Remote execution

Only the SSH-verified rented Linux hostname and RTX PRO 4000 Blackwell pass the
runtime guard. A personal machine is never an inference fallback. The loopback
Ollama service uses port 11435, cloud disabled, two request slots, context 16384,
and one loaded model. Record the model digest, actual 4B tokenizer inventory,
Ollama version, Python environment lock and GPU receipt before inference.

On the personal machine, start `scripts/monitor-rental-benchmark.py` with the
approved SSH host/port, remote project root, actual rental deadline and run path.
The password is prompted or supplied in the temporary process environment; it
is not persisted. Host keys must already be trusted by OpenSSH.
Create the new remote output directory, synchronize once, then keep the monitor
running. It downloads closed artifacts, verifies SHA-256 and acknowledges the
remote heartbeat only after a successful backup. Mutable report versions are
retained in local backup history. Two missed five-minute intervals block work.

On the rented host only, use `scripts/run-rental-benchmark.py` with
`--host-receipt`, `--phase all`, `--deadline-utc` and `--heartbeat`. The default
profile is `config/benchmark-gpu-6h-v001.json`. `--phase smoke` instead evaluates
two Dev questions across all three systems in an independent smoke directory;
this is not completion of Dev40. The complete Dev run must contain 120 successful
generation/judgment records before the main 900 records can start.

Two workers process question groups; each group contains all three systems in a
deterministically rotated order. One reference extraction is cached per question.
Gold is available only to evaluation. Raw responses, requests, token counts and
receipts are saved atomically. Uncertain requests are never reposted automatically.
Resuming validates frozen identities and retains completed work; errors need
explicit reconciliation. Replayed or recovered generation is excluded from fresh
inference latency and Dev throughput projections.

## Deadline, analysis and preservation

Stop admitting questions 30 minutes before the actual lease end; stop new model
calls 20 minutes before the end. Incomplete groups and uncertain requests are
retained. Slow Dev throughput does not authorize shrinking the 300-question set,
dropping agents/Judge or claiming a complete run. The report states actual counts.

Report Recall@1/3/5, MRR, nDCG@5 and All-gold-in-context by qrel level, before and
after agents; Claim P/R/F1, EM, Token F1; Faithfulness, Citation Support P/Coverage;
Contradiction, Unsupported Premise, Answer/Abstention/Generation Error/Judge Error;
answer and Judge timing, median/P95, fresh tokens/calls/replays. Paired bootstrap
differences use 10,000 samples and 95% CIs with observed paired denominators.
Missing judgments are not filled with zero. Article and document qrels are distinct.

Export JSON, per-query CSV, SVG/PNG figures, the protocol Mermaid diagram and a
blinded sample of up to 20 complete question groups for later human review.
Keep the alias key separate from reviewers. Self-judgment with the generator's
4B backbone is provisional, not independent validation or legal review.
No system is declared superior unless the measured results support that claim.

Dev-only stabilization exposed truncated selector IDs at 256 tokens and verbose
answers at 1024 tokens. Selectors therefore allow 512 tokens, answers 2048, with
at most four claims of 480 characters each. Reference extraction allows 12 atomic
claims of 240 characters each. These limits apply equally to all systems. The
retrieved evidence budget remains five chunks and 10,000 characters; the larger
context accommodates evaluation prompts without discarding evidence. Judge output
schema forbids positive citation-support flags when context is contradicted or
unknown. Failed runs and their raw outputs are retained as separate artifacts.

## Approved optional extension

The user subsequently authorized 100 additional Train questions, including
15 previously unmeasured and 85 previously evaluated for retrieval. The
`extension` preparation action freezes these in a separate release, disjoint
from Dev40 and primary300 by normalized question and URL. After all 900 primary
records succeed, the driver estimates extension cost from observed primary wall
time with 20% reserve. It starts only if the full 100-question estimate fits
before the 30-minute admission cutoff. Extension reports and figures are separate;
they never replace or silently expand the primary300 denominator.
