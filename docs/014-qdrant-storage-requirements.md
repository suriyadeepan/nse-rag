# F09.2 — Storage Engine Migration (Chroma + nodes.jsonl -> Qdrant) — Requirements

Source spec: `docs/feat/F09.2-qdrant-storage.md` (never committed). F09.1 docs: `docs/013-schema-manifest*.md`.

## Requirements
- R001 Qdrant backend behind config (`NSE_INDEX_BACKEND=chroma|qdrant`, default `chroma` until parity gate passes): collection `nse_equity_chunks`, dense vector `dense` dim 1536 cosine, sparse vector `bm25`, deterministic point IDs = UUIDv5 from F09.1 node identity (`doc_id|page_number|ordinal`, mirroring `sha256(doc_id|page|ordinal)[:32]`), preserving distinct identities for the 43 byte-identical duplicate PDFs.
- R002 Payload per point: canonical F09.1 metadata (`doc_id, doc_type, source_system, title, filing_date, symbol, isin, company_name, fiscal_period, category, source_url, local_path, sha256, file_size_bytes, supersedes_doc_id, legacy_circular_id`) + chunk fields (`text`, `page_number` 1-based, citation fields). Legacy archive `page` never stored/cited. Payload indexes: `doc_id, doc_type, symbol, isin, filing_date, legacy_circular_id`.
- R003 Embeddings (A001, operator-decided): OpenAI-compatible server at `192.168.1.39:8889/v1/embeddings`, model `default`, dim 1536 (verified live 2026-12-24: single + batch probes, HTTP 200). Config via `.env` only: `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL`, `EMBEDDING_API_KEY` (pydantic-settings style env reads consistent with existing secrets loading; never committed/logged). Same endpoint for offline migration and online query embedding. No OpenAI embedding calls on the Qdrant path.
- R004 Sparse: client-side BM25 sparse vectors (indices/values computed by our tokenizer at ingest/migration, query sparse vector at query time), deterministic and offline-testable. No server-side inference in v1.
- R005 Retrieval modes preserved: `dense`, `hybrid` (one Qdrant query, dense+sparse prefetches, shared pre-fusion filter, RRF), `hybrid-rerank` (Cohere sequential, >=6.2s pacing unchanged). Candidate top-k 30 (operator A004) and top-k 5.
- R006 Filters: optional `symbol` (upper), `isin` (F09.1 regex), `doc_type` (F09.1 enum), `from_date`/`to_date` (ISO, from<=to else HTTP 400) on CLI query + `POST /api/query`; applied to both prefetch branches before fusion. Omitted = unfiltered. Dates never inferred for missing `filing_date` (null excluded when a date filter is present).
- R007 Migration script `scripts/migrate_to_qdrant.py`: resumable, idempotent upserts; reads `nodes.jsonl` text/metadata, reconciles vs manifest + Chroma inventory (7,591 F001 PDFs / 36,853 chunks incl. 43 dup identities; 23 `downloaded` manifest records stay pending, not force-ingested); regenerates dense vectors via A001 endpoint in bounded batches; replaces a document's prior points before manifest `indexed` marking (F09.1 `build_local_indexes_incremental` contract extended, Chroma path unchanged).
- R008 Health: `GET /health` in qdrant mode reports backend, point count, manifest indexed-document count as separate measures; HTTP 503 when Qdrant unavailable, collection empty, or inventory invalid. Chroma-mode health behaviour unchanged.
- R009 Runtime: `infra/ec2/docker-compose.yml` adds Qdrant service (`qdrant/qdrant:v1.16.x` pinned after compat check) on private Compose network, named volume on EBS-backed path, app via service DNS; any host-published 6333 binds `127.0.0.1` only. No security-group/Terraform change in this feature; EC2 deployment is a later approved step (note: EC2 cannot reach the LAN embedding server — deployment decision deferred).
- R010 Rollback: Chroma deps, `nodes.jsonl` loader, and chroma backend retained until parity gate passes and rollback documented. No destructive ops.

## Invariants
- Manifest (SQLite) remains sole ingestion-status authority; Qdrant is state, not ledger.
- Answer/citation/insufficient-evidence, auth (F08.1), claim validation unchanged.
- Secrets only via `.env` locally / Secrets Manager on EC2; never logged, printed, or committed. `.env` never copied to EC2.

## Acceptance criteria
- Unit/integration offline (in-memory Qdrant): store upsert/replace/delete/count, filter validation+translation, pre-fusion filter enforcement in all modes, deterministic IDs, migration resume.
- Local Docker smoke: Qdrant service up, representative-subset migration, persistence across restart, health, filtered dense/hybrid queries.
- Parity gates (separate, provider-backed; fairness split 2026-12-24): **Gate A engine parity** — identical Qwen vectors/texts/sparse/k=30 in Chroma-vs-Qdrant, subset covering benchmark docs; rankings must match-quality (no Recall@5/MRR regression between stores). **Gate B system acceptance** — full Qdrant+Qwen 24-query benchmark vs historical F002 Chroma+OpenAI baselines (Dense 0.4375/0.4063, Hybrid 0.7083/0.5708, Hybrid+Rerank 0.7292/0.7153), hybrid p50 <= 0.521s. Gate A gates engine cutover; Gate B gates declaring the embedding-model switch acceptable. Report `eval/f09.2-parity-report.md`. Full-corpus migration is a gate before default switch/EC2 deploy.

## Scale horizon (operator, 2026-12-24)
- Corpus expected to reach ~1M chunks in future specs. F09.2 (36,853 chunks) ships unquantized but must benchmark INT8 and keep enable-later path; no design choice may make 1M infeasible (on-disk dense vectors are therefore required from day one).

## Deviations from spec (AGENTS.md / operator win)
- A001 overrides spec's provisional 1536-dim/OpenAI assumption: LAN embedding server, dim 1536.
- Branch `feat/qdrant-storage` per spec candidate (<=20 chars incl. prefix).

- **Gate B acceptance (2026-12-24, operator):** strict no-regression criterion narrowly failed on the temporary 4B model (see journal + eval/f09.2-parity-report.md); operator accepted the new system and directed merge/move-on. Recorded deviation; default backend remains chroma until T009 deployment.
