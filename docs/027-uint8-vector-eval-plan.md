# F10.7 Plan — uint8-storage vs full-vector (FP32) evaluation

Approved plan lives here. Implementation follows the TODO list
(`docs/027-uint8-vector-eval-todo.md`); history and evidence go in the journal
(`docs/027-uint8-vector-eval.md`). This is a measurement feature: no production code path
changes. New code is evaluation tooling only (`scripts/f107_*`, small helpers + tests).

## Design

1. **Corpus load**: read the 5 sample files, split on `<<<CHUNK-DELIMITER-9f3a7c>>>`, strip,
   index per file; record sha16 per chunk. Cross-check counts (38,937) and every
   ground-truth link in the eval JSON resolves to a loaded chunk.
2. **Embed once**: `PailEmbedder` (qwen3-embedding-8b-q4_k_m, trunc768+L2) over all chunk
   instances in tmux under `caffeinate -dimsu`. Cache vectors to a local file keyed by
   instance position so reruns never re-embed.
3. **Quantizer**: fit one global affine scale from corpus component values (stated quantile,
   clip, round → uint8 0–255). Unit tests pin bounds and determinism. Query vectors go
   through the identical map. (Per-vector min–max was rejected: it needs a sidecar scale
   per point and drifts from the fixed-map question being asked.)
4. **Build arms**: upsert the same points (deterministic ids from file+index, same payload:
   text + sha + provenance) into `f107_fp32` (Float32) and `f107_uint8` (Uint8). Wait for
   optimizer green, then record segment disk bytes.
5. **Retrieval eval**: embed the 100 queries with the same PAIL embedder, search both arms
   (dense-only for the headline; hybrid only if approved), compute the FR4 metrics overall
   and per category, plus A-vs-B rank correlation. Latency: repeated warm queries, p50/p95.
6. **Answer eval**: reuse the existing answering path (`answer_from_passages` with
   `_OpenCodeGoLLM` for muse-ember-1.1; a PAIL-backed LLM with the same interface for
   granite 4.1 — exact model id probed first, fail closed if absent). Both LLMs receive the
   *same retrieved passages per arm*, 100 questions × 2 arms × 2 LLMs. Judge with the
   approved judge setup (FR5): atomic-fact recall, correctness, faithfulness, numeric
   exact match, abstention precision/recall — all resumable (per-question JSONL, skip done).
7. **Report**: results doc with tables + adopt/reject recommendation against the approved
   thresholds; chat summary to the operator; journal entries with commands and evidence;
   scratch collections deleted after acceptance.

## Risks and mitigations

- PAIL granite 4.1 model id/availability unknown → T001 probe first; stop and report if absent.
- uint8 affine offset may bias cosine → that is a measured outcome; per-category tables show
  where it hurts (dense-neighbor categories first).
- Embedding 38,937 chunks via PAIL at batch 8 is slow → caffeinated tmux, vector cache,
  resumable batches; never claim done without counts.
- Duplicate chunk instances inflate recall for everyone equally → sha-based hit matching,
  stated in the report.

## Verification

- `uv run pytest` green (new unit tests included) before benchmark runs.
- Retrieval sanity: Arm A self-check — every ground-truth chunk is retrievable by its own
  text (Recall@1 = 1.0 probe on a sample) before trusting question numbers.
- Disk/latency numbers from Qdrant segment dirs and timed queries, recorded with commands.
