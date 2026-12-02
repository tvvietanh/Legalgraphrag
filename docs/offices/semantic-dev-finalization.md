# Complete a saved BGE-M3 dev run

The semantic driver supports `finalize` for a run whose dense index and all
80 retrieval records already exist. This recovers report generation failures,
including the Windows default encoding error when writing Vietnamese text.

```powershell
.venv\Scripts\python.exe scripts/run-semantic-dev.py status --workspace data/restored/kb-handoff-v001
.venv\Scripts\python.exe scripts/run-semantic-dev.py finalize --workspace data/restored/kb-handoff-v001
```

`finalize` acquires the same driver and experiment locks used during retrieval.
It reads the pinned public model assets locally, checks their checksums and
runtime fingerprint, verifies index/corpus binding and embedding cache coverage,
and independently checks every saved query/variant pair, metric and context span.
The protocol remains 40 dev questions, `vector` and `naive-graph`, top-k 5 and
10,000 context characters. Missing, modified or incomplete artifacts fail
validation; use `run` explicitly to resume unfinished computation.

Finalization creates no inference session, performs no retrieval, downloads no
assets and calls no generation API. It preserves the dense index, cache, result
records, recorded latencies, baseline report and experiment manifests. Both
`run` and `finalize` leave semantic active pointers unchanged; promotion is a
separate review decision. Extraction and legal review flags are unaffected.

The complete Markdown report is written as UTF-8 to a closed temporary file
before publication. The original driver state is retained byte-for-byte in
`finalization-input-state.json`. The following local artifacts accompany it:

- `validation.json`: independently checked records, metrics, evidence and cache coverage.
- `tfidf-vs-bge-comparison.json`: quality metrics with article/document labels separated;
  historical TF-IDF and Windows BGE latencies are explicitly not comparable across machines.
- `embedding-provenance.json` and `run-provenance.json`: finalization code hashes and
  observations are separate from measurement history. Missing historical code hashes,
  inference counters and maximum-token observations remain unknown (`null`). A prior
  no-truncation claim is labelled as historical evidence, not a new token measurement.
- `finalization-receipt.json`: protected input hashes, report hashes and zero-inference
  finalization receipt. The driver becomes `completed` only after these checks succeed.

These artifacts remain under the ignored `data/` directory. This is an INT8 dense
retrieval pilot, with upstream labels awaiting legal review; it is not a completed
evaluation of project graphs, agents, generation or the held-out 200-question test.
