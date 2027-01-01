# F10.7a journal — uint8 integration (local done, gates pending)

- Spec approved 2027-01-01 (`docs/feat/F10.7a-uint8-integration.md`).
- Code: `src/nse_rag/uint8_quantizer.py` promoted from F10.7 script;
  `QdrantChunkStore` creates `datatype=UINT8, on_disk=True`, quantizes
  upserts (`upsert_nodes`/`upsert_points`) and queries
  (`search_dense`/`search_hybrid`) at one choke point; scalar-INT8
  config + heal path and `int8_quantization` plumbing removed.
  Scale persisted per point payload (`uint8_scale`); resolution order:
  explicit > env `QDRANT_UINT8_SCALE` > payload > fit-on-first-batch >
  F10.7 reference scale. `ensure_collection` raises a clear error on
  non-uint8 collections pointing at the migration script.
- Migration script `scripts/f107a_migrate_uint8.py` (resumable:
  skips ids already in target). Local run: scale 0.13938669198,
  35,033 copied in 40.5 s, counts match, probes 5/5, snapshot taken
  first. Evidence: `eval/f107a-migration.json`.
- Tests: 289 passed (`uv run pytest`). New: quantizer unit tests,
  uint8 datatype assertions, FP32-rejection test.
- Measurements: `docs/028-uint8-integration-report.md`
  (disk 284 → 191 MB; speed flat; RAM caveat noted).
- STOPPED at spec §7 gates: merge approval, local FP32 deletion
  approval, then cloud (§5) + demo (§6), then cloud FP32 deletion.
