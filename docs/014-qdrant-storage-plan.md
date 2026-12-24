# F09.2 — Storage Engine Migration (Chroma + nodes.jsonl -> Qdrant) — Plan

- **P001 (R003)** `src/nse_rag/embeddings.py` (new): thin OpenAI-compatible client (stdlib/urllib or httpx if already transitive — check) for `POST /embeddings`: batched inputs, timeout, no key logging; `Embedder` protocol with `RemoteEmbedder` (A001 server) and test fake. Verify dim==1536 at collection-reconcile time; mismatch = hard error.
- **P002 (R001,R002,R004)** `src/nse_rag/qdrant_store.py` (new): collection create/reconcile (dense 1536 cosine on-disk, sparse bm25, payload indexes), deterministic UUID5 point IDs, client-side BM25 sparse encode (tokenizer parity with current `BM25Retriever` behaviour documented in tests), upsert/replace-doc/delete/count, filtered query (dense / hybrid-with-RRF via Qdrant prefetch+fusion).
- **P003 (R006)** `src/nse_rag/filters.py` (new): `QueryFilter` dataclass validated via F09.1 `DocumentMetadata` rules (ISIN regex, symbol upper, DocType enum, ISO dates, from<=to) + translation to Qdrant `Filter` (must/should/range on `filing_date`).
- **P004 (R005,R006)** `retrieval.py`: add qdrant retriever path sharing `RetrievalSettings`/reranker; same filter instance on both prefetches pre-fusion (assert via tests that excluded doc never appears in any mode).
- **P005 (R007)** `index_store.py`: backend dispatch (`open_local_indexes` gains qdrant mode returning a compatible handle or new `open_qdrant_indexes`); incremental path writes Qdrant points then `mark_status(indexed)`; `scripts/migrate_to_qdrant.py` resumable batch migration with inventory reconciliation report (counts by identity, never forced).
- **P006 (R006,R008)** `cli.py` filter flags (`--symbol/--isin/--doc-type/--from-date/--to-date`) on query; `api.py` `QueryRequest.filters` optional + `/health` qdrant reporting/503 semantics. Auth untouched.
- **P007 (R009)** `infra/ec2/docker-compose.yml`: app + qdrant services, private network, volume, loopback-only 6333 if published; pin image after `qdrant-client>=1.16,<2` compat check on Python 3.14 (`uv add`/`uv lock`).
- **P008 (acceptance)** Tests: `test_filters.py`, `test_qdrant_store.py`, extend `test_retrieval.py`; full `uv run pytest`; subset Docker smoke; full-corpus migration + F002 parity run (paced Cohere) recorded separately in journal + `eval/f09.2-parity-report.md`.

## Decisions ($decide)
- A001 DECIDED (operator): embedding server `192.168.1.39:8889/v1/embeddings`, model `default`, dim 1536 verified live 2026-12-24 (200 OK single+batch; earlier transient `No route to host` resolved). Keys only in local `.env` (`EMBEDDING_*`), never committed. Same endpoint offline+online. EC2 reachability deferred to deployment step.
- A002 DECIDED: client-side BM25 sparse (no server inference v1).
- A003 DECIDED: no metadata-prefixing of embedded text (preserve current indexed text).
- A004 DECIDED (operator): rerank candidate_top_k = 30 (was 20; spec proposal 60 rejected). Parity gate still binding: if 30 regresses vs F002 baselines, report/escalate before cutover rather than silently keeping it.
- A005 REVISED (operator, 2026-12-24): corpus expected to grow to ~1M chunks. At 1M x 1536 fp32 (~6GB raw vectors + HNSW graph) RAM becomes the binding constraint, so quantization/on-disk design matters. For F09.2 v1: ship unquantized, but benchmark scalar INT8 (quantile 0.99) on/off for recall/latency/memory and record results; collection must support enabling quantization later without data rewrite (Qdrant allows adding quantization config at segment level). Future 1M re-embed/migration must re-evaluate before choosing.
- A006 DECIDED: local-only delivery; no Terraform/EC2 deploy in F09.2.
- A007 DECIDED: filter set/validation per R006.

## Risks
- 1536-dim vectors: 36,853 x 1536 floats ~230MB raw fp32 in payload/index — on-disk dense + HNSW settings must be checked on target hardware; t3.small EC2 (2GB RAM) likely cannot serve this well — deployment gate must measure.
- LAN embedding server is a single point of failure for offline migration; migration must be resumable/batched so a server drop mid-run resumes by deterministic IDs.
- Client-side BM25 must match query-time tokenization exactly; tokenized at both ends by same function.
