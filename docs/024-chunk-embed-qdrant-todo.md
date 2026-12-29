# F10.4 TODO

- [x] T001 Preflight probe — route unblocked via /inference/go endpoint (journal 2026-12-29)
- [x] T001b Experiment E1 PAIL-vs-OpenCode vector equality — NOT equal, cosine 0.987 (journal)
- [x] T002 Probe (12 docs live, probe collection, no manifest writes) — 52 chunks, 0 failed
- [x] T003 Bulk chunk+embed 518 docs / 12,208 chunks, INT8, ledger live (1 retry after batched-upsert fix)
- [x] T004 Retrieval benchmark vs same-vector unquantized baseline (INT8 delta within noise)
- [x] T005 Restore test: scroll-rebuild 12,208 points + smoke queries (snapshot API not used)
- [x] T006 Audit clean: points==manifest, F001 7,548, 0 diffs outside F10.4, 0 circulars in new collection
- [x] T007 Offline tests + full suite (240 passed); journal close-out
