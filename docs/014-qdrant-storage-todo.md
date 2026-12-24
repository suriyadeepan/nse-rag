# F09.2 — Storage Engine Migration (Chroma + nodes.jsonl -> Qdrant) — TODO

Canonical task/status source. Track implementation / automated tests / real-world verification separately.

- [x] T001 Embedder client (P001) + A001 config; dim guard 1536. _Impl: done. _Tests: DeterministicEmbedder in store tests; live probe 200/dim1536. _Live: endpoint verified._
- [x] T002 Qdrant store (P002). _Impl: done. _Tests: test_qdrant_store (in-memory). _Live: Docker smoke pending._
- [x] T003 Filters (P003/R006). _Impl: done. _Tests: test_filters. _Live: pre-fusion enforced in store tests._
- [x] T004 Retrieval qdrant path (P004). _Impl: done. _Tests: all-mode filter tests (dense/hybrid; rerank shares hybrid candidates). _Live: pending parity._
- [ ] T005 Incremental ingest + migration script (P005/R007). _Impl: done. _Tests: small-corpus migration test. _Live: BLOCKED on ~2h LAN re-embed throughput; resumable script ready, run detached._
- [x] T006 CLI + API filters, health 503 semantics (P006). _Impl: done. _Tests: test_api (400 invalid ISIN, k=30), test_cli. _Live: pending Docker smoke._
- [x] T007 docker-compose Qdrant service + dep pin (P007). _Impl: done (compose config OK, client 1.21.0). _Tests: config validation. _Live: container smoke pending._
- [ ] T008 Full suite (84 passed) + Docker subset smoke + parity gate (P008). _Impl: tests done. _Live: PENDING — full migration ~2h at measured throughput; parity report not yet produced. Default remains chroma._
