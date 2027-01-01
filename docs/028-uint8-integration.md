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
- Operator approved all gates 2027-01-01. Committed `0fa4bf7` +
  `2418594` (demo env), pushed. Local FP32 deleted (snapshot kept).
- Cloud: snapshot first, migration via SSH tunnel (deviation from
  snapshot-transfer route; same data, identical scale 0.13938669198,
  35,033/35,033, probes 5/5, disk 284 -> 191 MB).
- Image `nse-rag:u8-2418594` built on PAIL (amd64), pushed to ECR,
  demo container redeployed; note: `aws ecr get-authorization-token
  --query authorizationToken` with text output returned null here —
  JSON output path used instead.
- Demo: 4/5 passed (Q001/Q003/Q004/Q005 correct + cited; Q002
  abstained). Evidence `eval/f107a-demo-answers.json`,
  `eval/f107a-migration-cloud.json`. Cloud FP32 deleted after demo.
- Token hiccup: first regenerated token was mis-read (container ID
  matched the hex regex); regenerated again and saved to
  `~/.f106-demo-token`. EC2 temp env/token files removed.

- UI fix: bearer token field now always visible/authoritative; a 401 clears the stale saved token. Current demo token saved locally at `.f107a-demo-token` (gitignored, never commit).
- Operator observation (2027-01-01, live `/ui` use): answer generation
  feels at least 2x slower than before the uint8 switch. Recorded as a
  user observation, not a controlled measurement — F10.7 measured mean
  answer latency ~7.3 s for both arms, and demo answers here took
  3.9-12.5 s. Worth a controlled before/after latency run if it matters.
