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
