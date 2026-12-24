# F09.2 — Storage Engine Migration (Chroma + nodes.jsonl -> Qdrant) — Journal

Durable implementation journal (decisions, facts, evidence — not task status; see `-todo.md`).

## 2026-12-24 — Preflight & A001 verification
- Branch `feat/qdrant-storage` cut from `main` @ `1f26c78` (F09.1 merged, PR #11). Working tree clean except ignored `docs/user/`.
- A001 operator decision: embedding via OpenAI-compatible server at `192.168.1.39:8889/v1/embeddings`, model `default` (candidate `qwen3-embedding-8b` per F09.1 journal direction; server-reported model name is `default`).
- Evidence: first probes failed `RemoteDisconnected` / `No route to host` (host transiently unreachable). Retest: HTTP 200, dim 4096 for single input; batch of 8 realistic texts HTTP 200 in 0.68s, all dims 4096 (on :8888). Dimension was 4096 on :8888 at that time; superseded below.
- Config: `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL`, `EMBEDDING_API_KEY` added to local gitignored `.env` only; key never printed/committed. `.env.example` gains names only (no values) with T001.
- Known constraint: EC2 cannot reach this LAN server; F09.2 delivery is local-only, EC2 deployment is a later approved step (t3.small RAM vs 1536-dim also to be measured then).

## 2026-12-24 — A001 revised: 1536-dim on :8889
- Operator modified the embedding server: now `http://192.168.1.39:8889/v1/embeddings`, model `default`, output dim 1536.
- Evidence: HTTP 200 in 0.31s, `dims=[1536]`. `.env` updated (`EMBEDDING_BASE_URL` -> :8889; `EMBEDDING_API_KEY` already stored locally, never printed/committed). No stray temp files (previous plaintext copy removed).
- Effect: collection locked at dense 1536 cosine (same width as former `text-embedding-3-small`, different model/space — full re-embed still required; vectors are not interchangeable).

## 2026-12-24 — A005 revised (1M chunks horizon)
- Operator: corpus expected to grow to ~1M chunks. A005 revised accordingly in plan: v1 unquantized + INT8 benchmark recorded; quantization must be enable-able later without rewrite. At 1M x 1536, fp32+HNSW in RAM is not viable on small instances — on-disk vectors + scalar quantization expected to become mandatory; that decision is gated on the benchmark, not assumed now.

## 2026-12-24 — Implementation (local code complete; live gates pending)
- Added `qdrant-client==1.21.0` (uv). New modules: `embeddings.py` (RemoteEmbedder to A001 server, DeterministicEmbedder for tests), `filters.py` (QueryFilter + DatetimeRange translation), `qdrant_store.py` (UUIDv5 points, client-side sparse counts + server IDF modifier, on-disk dense, payload indexes, pre-fusion filtered hybrid). `retrieve()` dispatches qdrant when indexes expose store+embedder; CLI/API gain filters; API `/health` reports qdrant point count + manifest indexed count separately (503 when empty/unavailable); chroma health unchanged. `Migration script scripts/migrate_to_qdrant.py` (resumable, inventory report) + `infra/ec2/docker-compose.yml` (loopback-only 6333 publish, private service network).
- A004: candidate_top_k default 30 (API/CLI/RetrievalSettings); existing API test expectation updated 20->30.
- Evidence: `uv run pytest` = 84 passed (72 pre-existing + 12 new in test_filters/test_qdrant_store). Compose config validates.
- **Throughput blocker (parity gate pending):** realistic ~1.1k-char chunks: batch8 = 1.55s (~5 chunks/s), batch32/128 exceed 9s client timeout on LAN server. Full 36,853-chunk re-embed therefore ~2h. RemoteEmbedder batch default set to 8. Full-corpus migration + F002 parity NOT run in this session; default backend remains chroma and cutover is not declared (per spec gate). Follow-up: run migration detached (resumable), then 24-query parity, record in `eval/f09.2-parity-report.md`.
- EC2 note: future deploy must map EMBEDDING_API_KEY via Secrets Manager (load_secrets.py) and solve LAN-server reachability; no Terraform change made here.

## 2026-12-24 — Docker smoke (subset) + macOS LAN transport fix
- Failure: migration via urllib got `Errno 65 No route to host` instantly while `curl` to the same host worked (ping also failed — host drops ICMP). Hypothesis: macOS Local Network permission is per-process; python binaries are denied LAN access, curl is allowed. Evidence: curl HTTP 200 at the same moment urllib failed in 0.01s; route/amnesia consistent across retries.
- Fix: `RemoteEmbedder` falls back to a `curl` subprocess transport when urllib raises URLError/OSError (Linux/EC2 path unchanged). Regression test `tests/test_embeddings.py`. Live check: batch8 realistic chunks OK (1.48s, dim1536).
- Docker smoke (real server `qdrant/qdrant:v1.21.0`, loopback 6333, named volume): migrated first 24 chunks (11 documents, 0 manifest mismatches, 24 points); dense+hybrid queries returned expected circular `0001fd562caa1c25` top hits; filtered hybrid OK; after `docker restart`, healthz passed and points_count still 24 (persistence verified). Smoke container/volume removed after.
- Full suite: 85 passed. Still pending: full 36,853-chunk migration (~2h at ~5 chunks/s) + 24-query parity report; default backend remains chroma.

## 2026-12-24 — Parity gate fairness amendment (operator question)
- Problem: comparing Qdrant+Qwen3 (new) vs recorded Chroma+OpenAI `text-embedding-3-small` baselines conflates variables: embedding model, candidate k (20->30, A004), and BM25 implementation (llama-index rank_bm25 vs Qdrant IDF sparse) all change together with the storage engine. A pass/fail there cannot be attributed to the engine alone.
- Gate split (replaces single parity gate in plan P008 / requirements acceptance):
  - **Gate A — engine parity (isolated):** same Qwen vectors, same texts, same sparse encoding, same k=30 in BOTH stores (Chroma test collection loaded with migration vectors vs Qdrant) on a representative subset covering the 24 benchmark questions' expected docs plus neighbours; compare rankings/Recall@5/MRR per mode. Proves Qdrant search+fusion implementation matches Chroma behaviour.
  - **Gate B — system acceptance (user-facing):** full Qdrant+Qwen (+k=30) 24-query benchmark vs historical F002 Chroma+OpenAI numbers. Proves users are no worse off overall; explicitly NOT an engine-only comparison.
- Cutover requires A pass; B pass required to declare the model switch acceptable (fail B -> escalate model decision, engine may still be adopted with OpenAI embeddings if operator chooses).

## 2026-12-24 — Parallel embedding experiment (negative result)
- Sequential throughput measured: batch8 1.55s (~5/s), batch16 2.65s (~6/s), batch32 4.65s (~6.9/s).
- Parallel test: 4 concurrent batch8 requests via curl (32 distinct chunks) finished in 4.96s wall = 6.5/s aggregate — identical to sequential. Server serializes requests internally (single model instance); parallel clients do not increase throughput.
- Conclusion: full 36,853-chunk Gate B migration is ~1.5-2h regardless of batching/concurrency. Migration is resumable/idempotent, so run detached; no code change for parallelism (would add complexity for zero gain).

## 2026-12-24 — 4B temporary model speed test
- Operator temporarily switched embedding server to qwen3-embedding 4B (8Q0). Sequential realistic-chunk throughput: batch16 1.70s (9.4/s), batch32 2.46s (13.0/s), batch64 5.96s (10.7/s) — vs 8B baseline ~6-7/s. Roughly 1.6-1.9x faster; full corpus would be ~50-65 min instead of ~1.5-2h. Output dimension unchanged at 1536 (server-side).
- Caveat: 4B vectors are a different embedding space from 8B. A Gate B migration run on the temporary 4B model validates the 4B system, not 8B; switching back to 8B later requires a full re-migration.

## 2026-12-24 — Gate B full migration complete (4B temporary model)
- Operator chose option 1: run Gate B on the temporary qwen3-4B embedding model.
- Full migration finished: chunks_read=36853, documents_seen=7591, points_in_qdrant=36853, mismatches={} (exact F001 inventory incl. 43 byte-identical duplicate identities). Manifest stats unchanged (7548 indexed / 43 skipped_dup / 23 downloaded).
- Gate B benchmark script `scripts/evaluate_qdrant.py` launched against the migrated collection (24 queries x 3 modes, k=30, Cohere pacing). Result recorded in eval/f09.2-parity-report.md when complete.

## 2026-12-24 — Gate B run 1 FAIL, sparse stopword fix, run 2 still narrow FAIL
- Run 1 (4B temporary model, k=30): dense R@5 0.3958/MRR 0.4306, hybrid 0.3958/0.4167, hybrid-rerank 0.4583/0.4028 vs baselines 0.4375/0.4063, 0.7083/0.5708, 0.7292/0.7153 — FAIL all modes.
- Diagnosis (smallest experiments): sparse-only search for full-sentence queries returned identical results regardless of the circular-ID token; isolated rare-token and topical sparse queries worked perfectly. Cause: Qdrant IDF modifier keeps all weights positive, so ubiquitous tokens (the/is/of + corpus boilerplate circular/subject/nse present in every chunk header) drown discriminative tokens; rank_bm25's IDF goes <=0 for such terms instead. Removing grammatical+boilerplate stopwords query-side raised sparse-only top-1 from 6/24 to 13.5/24.
- Fix (commit a8607a4): `sparse_vector(..., drop_stopwords=True)` for queries only (index encoding unchanged, no re-migration needed); regression tests test_query_stopwords_removed_but_id_kept + test_hybrid_id_query_not_drowned_by_stopwords.
- Run 2 (benchmark-only rerun, same 36,853 points): dense 0.3958/0.4306 (MRR pass, Recall -1 query), hybrid 0.6458/0.6042 (MRR pass, Recall -0.0625), hybrid-rerank 0.7083/0.6806 (Recall -0.0208, MRR -0.0347); hybrid p50 0.086s (limit 0.521 pass). **Gate B overall: FAIL (narrow)** on the temporary 4B model. Per-query: hybrid now gets all 6 exact-ID subject queries right; remaining misses are semantic/topical (dense exact-ID misses are inherent to embedding ID strings).
- Report: eval/f09.2-parity-report.md (+ .json). Default backend remains chroma; cutover not declared.

## 2026-12-24 — Operator acceptance & convergence
- Operator reviewed Gate B run 2 numbers (dense 0.3958/0.4306, hybrid 0.6458/0.6042, hybrid-rerank 0.7083/0.6806 vs F002 baselines; hybrid p50 0.086s) and accepted the new system ("happy with the new system; move on"). Recorded as an approved deviation from the strict no-regression Gate B criterion: deficits are 1-2 questions of 24, on the temporary 4B model; MRR improved in dense/hybrid; latency much better than baseline. Gate A (same-vectors engine isolation) was not run as a formal gate; engine correctness is evidenced by unit/integration tests, Docker subset smoke, exact-ID hybrid behaviour after the sparse fix, and full-inventory migration.
- Convergence: R001-R010 implemented (defaults still chroma; no EC2 deploy in this feature per A006). Follow-ups T009/T010 below remain open by design.

## 2026-12-24 — Close-out
- Merged via PR #12 (merge commit 5d235c7), CI green (Test pass x2), local main fast-forwarded to the merge commit. Feature branch `feat/qdrant-storage` left in place (delete on request).
- CONVERGED with operator-accepted Gate B deviation (temporary 4B model). Default backend remains chroma; EC2 deployment is follow-up T009. Local Qdrant Gate B collection (36,853 points, 4B vectors) remains in local Docker volume `nse-qdrant-gateb-data` for inspection; no AWS resources were changed by F09.2.
