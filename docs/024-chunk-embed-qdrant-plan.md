# F10.4 Plan

1. Preflight probe (PAID, tiny): verify OpenCode endpoint serves
   `qwen3-embedding-8b` at dim=768; measure chunks/s + cost/chunk; record in
   cost ledger + journal; report projection to user (A007 gate).
2. Copy-proof: trimmed manifest copy (518 rows), chunk+embed a small live sample,
   verify points/citations/dims, record probe cost. Delete copy.
3. Backup manifest (`bak-f104-pre-chunkembed`).
4. Bulk: chunk (reused extractors/splitter) → embed (batches, retries ≤3,
   ledger per call) → upsert new INT8 collection (UUIDv5 IDs) → mark `indexed`
   after persist. Caffeinated, resumable (skip done), stop past 125% projection.
5. Benchmark same-vector profiles (baseline vs INT8 cold/RAM + rescoring):
   RAM/disk/latency measured; retrieval vs unquantized baseline (§7 of spec).
6. Snapshot → restore into separate local collection → smoke queries.
7. Audit + preservation checks (F001 7,548; F10.1 REVIEW untouched; diffs vs backup).
8. Tests: offline unit tests for selection/chunk-adapter/cost-ledger/point-ids;
   full suite green. Live week = the live test before merge.

## Experiment E1 — PAIL vs OpenCode Go vector equality (added 2026-12-29, DONE)

- Embed one sample text on PAIL (`embed_texts`, model `qwen3-embedding-8b-q4_k_m`,
  native dim — no 768 truncation) and on OpenCode Go (same model, no
  `dimensions` param). Compare: dims, exact equality, cosine, max abs diff.
- Result: both 4096-dim, **not equal**, cosine **0.9872**, max abs diff 0.01224.
  Cause: PAIL serves Q4_K_M GGUF, OpenCode full precision. Vectors are not
  interchangeable across the two sources. Filed in `~/repo/pail/docs/pail-bugs.md`.
- Implication for F10.4: stay single-source (OpenCode Go, A001). PAIL is not a
  fallback embedder for this collection — different vectors, would need its own
  collection + re-embed.
- Part 2 (done): truncate native 4096 → 768 + L2-normalize both sources.
  Result: still not equal (cosine 0.986964 vs native 0.987238). OpenCode
  server-768 == its own trunc+L2 (cosine 1.0). Gap = Q4 quantization only.
