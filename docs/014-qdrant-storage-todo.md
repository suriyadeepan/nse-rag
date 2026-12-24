# F09.2 — Storage Engine Migration (Chroma + nodes.jsonl -> Qdrant) — TODO

Canonical task/status source. Track implementation / automated tests / real-world verification separately.

- [x] T001 Embedder client (P001) + A001 config; dim guard 1536. _Impl: done. _Tests: DeterministicEmbedder in store tests; live probe 200/dim1536. _Live: endpoint verified._
- [x] T002 Qdrant store (P002). _Impl: done. _Tests: test_qdrant_store (in-memory). _Live: Docker smoke DONE (see T007/journal)._
- [x] T003 Filters (P003/R006). _Impl: done. _Tests: test_filters. _Live: pre-fusion enforced in store tests._
- [x] T004 Retrieval qdrant path (P004). _Impl: done. _Tests: all-mode filter tests (dense/hybrid; rerank shares hybrid candidates). _Live: Gate B benchmark run (see T008)._
- [x] T005 Incremental ingest + migration script (P005/R007). _Impl: done. _Tests: small-corpus migration. _Live: full migration on 4B model complete — 36,853 points / 7,591 docs / 0 mismatches._
- [x] T006 CLI + API filters, health 503 semantics (P006). _Impl: done. _Tests: test_api (400 invalid ISIN, k=30), test_cli. _Live: Docker smoke DONE (see T007)._
- [x] T007 docker-compose Qdrant service + dep pin (P007). _Impl: done (compose config OK, client 1.21.0). _Tests: config validation. _Live: DONE — v1.21.0 container, subset migration+queries+persistence across restart (see journal)._
- [x] T008 Full suite (87 passed) + Docker smoke + Gate B (P008). _Live: Gate B narrow FAIL on temporary 4B model ACCEPTED by operator 2026-12-24 as recorded deviation (hybrid R@5 0.6458 vs 0.7083, rerank 0.7083 vs 0.7292, dense 0.3958 vs 0.4375; see eval/f09.2-parity-report.md + journal). CONVERGED with deviation; default remains chroma._
- [ ] T009 EC2 deployment of Qdrant backend (follow-up): embedding-server reachability from EC2, EMBEDDING_API_KEY via Secrets Manager, Terraform plan with approval, compose rollout, default-backend switch. _Not in F09.2 scope._
- [ ] T010 Optional: formal Gate A same-vectors Chroma-vs-Qdrant comparison + 8B re-migration/Gate B rerun if 8B chosen over 4B._
