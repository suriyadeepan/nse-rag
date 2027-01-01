# F10.7 Requirements — uint8-storage vs full-vector (FP32) evaluation

## Goal

Decide, with measurements, whether Qdrant **uint8 vector storage** (vectors stored natively as
1-byte values — only the small copies kept, no FP32 originals) can replace full FP32 vector
storage without hurting retrieval or answer quality, and quantify the disk saving.

Context: on 2027-01-01 we measured that Qdrant scalar INT8 *quantization* does not save disk
(282 MB vs 260 MB on identical twin collections) because Qdrant keeps the FP32 originals next
to the int8 codes. uint8 *storage* (`VectorParams.datatype=Uint8`) is the version that
actually discards the originals. This feature evaluates that version properly.

## Corpus and evaluation set (fixed inputs)

- `eval/nse-rag-EVAL100B.json` — 100 questions, 116 ground-truth chunk links, 8 abstention
  questions (2 with no ground-truth chunk), 10 multi-hop questions.
- Corpus files: `data/chunk_samples/chunks_sample_1..5.txt` — 38,937 chunk instances,
  delimiter `<<<CHUNK-DELIMITER-9f3a7c>>>`. (Instances may repeat across files: the samples
  were drawn with replacement.)
- Chunk identity: split file on the delimiter, strip whitespace, index is 0-based per file;
  `chunk_sha256` = first 16 hex chars of SHA-256 of the stripped text (per eval metadata).
- Category mix: exact_fact_numeric 20, dense_neighbor_disambiguation 16,
  tabular_financial_reasoning 14, paraphrased_semantic 14, identifier_code_regulatory 10,
  multi_hop_synthesis 10, ocr_noisy_multilingual 8, abstention_hallucination_trap 8.

## Functional requirements

- FR1 Two Qdrant collections built from the **same** embedded vectors:
  - Arm A `f107_fp32`: `datatype=Float32`, no quantization config (full-vector storage).
  - Arm B `f107_uint8`: `datatype=Uint8`, vectors quantized to 0–255 before upsert,
    no quantization config, no FP32 originals anywhere.
  - (Optional Arm C `f107_int8quant`: scalar INT8 quantization as in production today —
    included only if approved; see Open decisions.)
- FR2 Embeddings: PAIL `qwen3-embedding-8b-q4_k_m` via existing `PailEmbedder`
  (truncate to 768 + L2-normalize, the F10.4 space). Both arms use identical vectors;
  Arm B quantizes copies of them.
- FR3 uint8 quantization rule (deterministic, unit-tested): one global affine map fitted on
  the corpus vectors (scale from a stated component quantile, clip to 0–255, round).
  Queries are quantized with the same map. The offset terms this introduces under cosine
  distance are a measured risk, not an assumption.
- FR4 Retrieval evaluation against ground-truth chunks for both arms: Recall@1/3/5/10,
  MRR@10, nDCG@10, multi-hop all-gold Recall@K, per-category breakdown, and Kendall tau
  rank correlation between Arm A and Arm B top-10 lists. Duplicate chunk instances
  (same sha from several files) count as hits for the same ground-truth sha.
- FR5 Answer evaluation, two phases, everything else held equal (same passages per arm):
  - Phase 1: answering LLM = PAIL **granite 4.1** (exact PAIL model id confirmed by a
    probe task before any run; fail closed if unavailable).
  - Phase 2: answering LLM = **muse-ember-1.1** via OpenCode Go (`_OpenCodeGoLLM` in
    `src/nse_rag/answer.py`, standing rule: never `gpt-4.1-mini`).
  - Metrics per arm per LLM: atomic-fact recall (using each question's `atomic_facts`),
    LLM-judge correctness, faithfulness/groundedness, numeric exact match on
    exact_fact_numeric questions, abstention precision/recall.
- FR6 Performance benchmarks per arm: on-disk bytes (segment dirs), index build time,
  retrieval latency (warm, p50/p95 over repeated runs), answer latency per LLM.
  Embedding time is measured once and reported separately (shared by both arms).
- FR7 Report: `docs/027-uint8-vector-eval-results.md` with result tables per metric/arm/LLM,
  per-category breakdowns, disk/latency tables, and a clear adopt/reject recommendation.
  Raw per-question results in `eval/f107-results.json(l)`. A short summary is shown to the
  user in chat. No recommendation without its evidence tables.

## Non-functional requirements

- All runs local: local Qdrant server + PAIL on the tailnet. No EC2/production changes.
- Scratch collections only (`f107_*`); production collections untouched. Scratch collections
  deleted after the report is accepted.
- Long jobs (embedding 38,937 chunks on PAIL, answer runs) run caffeinated in tmux
  (`caffeinate -dimsu`), per standing rule.
- Secrets only via environment (`.env` / pydantic-settings); nothing secret in code, logs,
  or the report.
- Unit tests for: quantization round-trip bounds, chunk loading/sha mapping against the
  eval file, and metric computations (recall/MRR/nDCG on hand-checked examples).
  Tests must pass before any benchmark number is trusted.

## Acceptance criteria (proposed thresholds — for approval)

- The run is complete when all 100 questions have retrieval results in both arms and
  answers in both LLM phases (400 answers), with zero unexplained failures.
- Suggested adoption bar for uint8 storage: Recall@10 drop ≤ 1 point vs FP32, atomic-fact
  recall drop ≤ 2 points in both LLM phases, and a measured disk saving reported to
  one decimal place. Below the bar → recommendation is "keep FP32".

## Out of scope

- Changing production storage, EC2, or the serving code path.
- Moving chunk *text* out of Qdrant (separate idea, not this feature).
- Re-embedding with any model other than PAIL qwen3-8B.

## Open decisions (needs operator approval)

1. Arms: A/B only, or also Arm C (scalar INT8 quantization, current production config) as a
   reference? Context only — it never saves disk.
2. Retrieval mode for the headline comparison: dense-only (recommended — isolates the
   vector-storage effect) or production hybrid (dense+sparse BM25, which dilutes the effect)?
3. Answer judge: one fixed judge for both LLM phases (recommended: muse-ember-1.1) vs each
   answering model judging itself vs no LLM judge (atomic-fact checks only)?
