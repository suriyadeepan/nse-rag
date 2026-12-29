# F10.4 Journal — Chunking, Embedding & Local Qdrant

## 2026-12-29 — Start + preflight probe BLOCKED (external route)
- Spec `docs/feat/F10.4-chunk-embed-qdrant.md`; decisions A001–A007 resolved.
  Branch `feat/f10.4-chunk-embed` from main `741ccff`. Baseline suite: 231 passed.
- Hypothesis: OpenCode Go serves `qwen3-embedding-8b` embeddings at dim=768.
- Smallest experiment (2 tiny sentences, no bulk spend):
  - `GET https://opencode.ai/zen/go/v1/models` → lists `qwen3-embedding-8b`. OK.
  - `POST https://opencode.ai/zen/go/v1/embeddings` (dim=768) → **404 empty**.
    Path variants (`/zen/go/embeddings`, trailing slash) → 405/404 empty.
    Go-subscription endpoint does not serve embeddings.
  - `POST https://opencode.ai/zen/v1/embeddings` (same model/dim) → **402**:
    "billed from your balance, not your Go subscription. Your balance is empty."
- Conclusion: model+dim param exist, but no working paid route today.
  User decision needed: (a) top up OpenCode Zen balance (pay-as-you-go —
  also the only route where per-chunk cost tracking is meaningful), or
  (b) re-decide embedder (proved LAN path, 1536, free/local). No fallback taken.
- Cost ledger so far: $0 spent (all probe calls rejected before billing;
  provider returned no usage). A007 projection: not yet computable.

## 2026-12-29 — A001 route unblocked + Experiment E1 (PAIL vs OpenCode vectors)

- User supplied the correct Go embeddings endpoint:
  `https://opencode.ai/inference/go/openai/v1/embeddings` (Go keys gained
  embeddings 2026-11-30; older `/zen/go/v1` 404 and `/zen/v1` 402-balance results
  above are superseded). Model `qwen3-embedding-8b`, price **$0.01 per 1M input
  tokens**. Probe: `dimensions=768` → every vector exactly 768; usage returns
  `prompt_tokens` + `opencode.list_cost` (44 tokens → $4.4e-07) for the ledger.
  Note: urllib gets 403 from this host; curl works (RemoteEmbedder curl
  fallback covers this).
- **E1 result (PAIL vs OpenCode, native dim):** both 4096-dim, **not equal**,
  cosine 0.9872, max abs diff 0.01224. PAIL = Q4_K_M GGUF vs OpenCode full
  precision. Filed as documented divergence in `~/repo/pail/docs/pail-bugs.md`.
  F10.4 stays single-source OpenCode (A001); PAIL is not a drop-in fallback.
- Cost so far: probes ≈ $0.0000007 list cost. Bulk projection comes at T002.

## 2026-12-29 — E1 part 2: truncate+L2 to 768, still not equal

- Method: take E1 native 4096 vectors, truncate to first 768, L2-normalize.
  Also fetched OpenCode server-side `dimensions=768` for the same text.
- Results: cos(trunc768+L2 PAIL, trunc768+L2 OpenCode) = **0.986964**
  (native was 0.987238 — truncation costs ~0.0003). Max abs diff 0.02094.
  OpenCode server-768 == its own trunc+L2 (cosine 1.0, diff 7e-9), so
  PAIL-768 vs OpenCode-server-768 is the same 0.986964. **Not equal.**
- Conclusion: the PAIL↔OpenCode gap is GGUF Q4 quantization, not truncation.
  L2-truncation is a sound 768 method within one source; across sources the
  spaces stay different. F10.4 unchanged (single-source OpenCode, A001).

## 2026-12-29 — Experiment 3/3.1: cross-source (PAIL docs × OpenCode queries) vs same-source

- Setup (`scripts/probe_cross_source_retrieval.py`): stratified 100 of 518
  F10.3 keep docs (all 10 tier×type×source×kind strata; reg30 46, crisil 22,
  ind_ra 20, fin-res 3, investor 2, ipo 2, care 2, transcript/sebi-circ/annual 1).
  Doc vector = first 6000 chars of extracted text. Exp3: PAIL docs (native 4096
  → trunc768+L2) × OpenCode queries (768). Exp3.1: OpenCode docs+queries (768).
  20 gold questions per set; metrics Recall@1/5/10 + MRR over full ranking.
- Set A (named questions, company names included): BOTH arms perfect —
  R@1=R@5=R@10=MRR=1.000, every gold rank 1. Ceiling effect: name tokens make
  the test unable to detect any cross-source penalty. Reported for completeness.
- Set B (name-free paraphrased questions, added after seeing the ceiling):
  - Exp3 cross:   R@1 0.60, R@5 0.85, R@10 0.85, MRR 0.7254
  - Exp3.1 same:  R@1 0.65, R@5 0.85, R@10 0.85, MRR 0.7607
  - Degradation: R@1 −7.69% (one question), R@5/R@10 0%, MRR −4.64%.
  - Shared failures in both arms (ranks 11–18): Crisil-migrated, Nhava Sheva,
    Swara questions — topic ambiguity among similar docs, not source effects.
- Caveats: n=20 questions (1 question = 5 recall points — noisy);
  single-vector-per-doc protocol (first 6000 chars), not production chunking.
- Cost: OpenCode 118,707 tokens total across both runs ≈ $0.00119 list.
  PAIL docs embedded in 54s for 100 docs. Full numbers: `eval/f10.4-exp3-cross-source.json`.
- Conclusion: cross-source penalty is small at 768 (≤1 question in 20) but
  vectors still must not be mixed in one collection (E1). F10.4 single-source
  OpenCode stands; this also bounds the damage if a future query-side model
  ever differs from the doc-side model.

## 2026-12-29 — A001 revised (local docs + OpenCode queries); probe + bulk start

- User reversed A001 docs side after E3: documents embedded on LOCAL PAIL
  (free), queries on OpenCode Go 768. Spec §2 A001 updated accordingly:
  PAIL native 4096 → truncate768 + L2 for docs; OpenCode `dimensions=768`
  for queries. Cost ledger now mostly tracks OpenCode queries (~pennies)
  + local $0 entries with seconds.
- Code: `PailEmbedder` + `truncate_l2` + RemoteEmbedder `dimensions`/403-curl
  fallback (`embeddings.py`); INT8 quantization option + tier/source payload
  indexes (`qdrant_store.py`); `chunk_embed.py` (splitter/HTML page=1/selection/
  ledger); `scripts/chunk_embed_f104.py`; tests `test_f104_chunk_embed.py` (9).
  Full suite: 240 passed.
- Probe (12 docs, probe collection, no manifest writes): 52 chunks, 14s, 0 failed.
- Backup `manifest.sqlite3.bak-f104-pre-chunkembed` taken. Bulk started in
  caffeinated tmux (518 docs). Space probe OK before bulk.

## 2026-12-29 — Bulk complete + audit + retrieval benchmark (CONVERGED)

- Bulk (caffeinated tmux, resumable): 518/518 indexed, **12,208 chunks/points**,
  0 failed final. First pass 517 + 1 retry: `sebi-final_offer:106385` (1,672
  chunks) first hit Qdrant HTTP 400 oversized single upsert; fixed by batching
  store upserts at 256 points (`qdrant_store.upsert_nodes`), rerun succeeded.
  Two SEBI offer docs + annual report dominate time (~400–490s each).
- Probe: 12 docs / 52 chunks / 14s / 0 failed (probe collection deleted).
- Audit (`eval/f10.4-chunkembed-audit.md/.json`): manifest chunk sum ==
  Qdrant points (12,208). F001 indexed excl. F10.4: 7,548 live == backup.
  Status/filter_reason diffs outside F10.4 rows: 0. Circular docs in new
  collection: 0. Categories: reg30 253, crisil 114, ind_ra 106, fin-res 13,
  investor 9, care 9, ipo 9, transcript 3, sebi-circ 1, annual 1.
- Collection `f104_chunks_768` verified server-side: size 768, cosine,
  on_disk, INT8 quantization (quantile 0.99, always_ram=false), status green.
- Retrieval benchmark (`eval/f10.4-retrieval-benchmark.json`): OpenCode queries
  (20 hard name-free Exp3 questions) over 12,208 chunks:
  production INT8 R@1 0.60 / R@5 0.75 / R@10 0.85 / MRR 0.6777;
  same-vector unquantized baseline R@1 0.55 / R@5 0.75 / R@10 0.85 / MRR 0.6409.
  INT8 delta within noise (n=20; no degradation). Restore test: scroll-rebuild
  12,208 points into temp collection, smoke ranks [3,1,1], temp deleted.
- Cost: docs embedded locally on PAIL = $0 (ledger seconds only). OpenCode
  spend this feature: Exp3 118,707 tokens ≈ $0.00119 list + eval queries
  91 tokens ≈ $0.0000009. A007 gate noted: probe projection for docs = $0
  (local), so the 125% rule never engaged; query costs reported from usage.
- Tests: `IS_TESTING=1 uv run pytest -q` → 240 passed (231 baseline + 9 new).

## 2026-12-29 — RAM and disk use during query (measured live)

- Method: `docker stats` on container `nse-qdrant-gateb` while sending
  3,000 search queries (`POST /points/query`, `using=dense`, limit 10)
  against collection `f104_chunks_768` (12,208 points). Disk measured with
  `du` inside the container volume (`/qdrant/storage`).
- RAM: idle 212 MiB; under query load 212-213 MiB (flat, no rise).
  Container limit 1.913 GiB, so ~11% used. CPU spiked briefly to ~42%
  during the query burst, then back to near 0%. Query speed: 3,000
  queries in 7.21s (~415/sec). The 213 MiB is the whole container
  (both collections); the new collection alone is less.
- Why RAM stays flat: dense vectors `on_disk=True`, INT8 quantization
  `always_ram=False`, payload on disk, BM25 index on disk. Only the
  HNSW search graph (`on_disk=False`, m=16) sits in RAM, and it is
  small at 12,208 points.
- Disk: `f104_chunks_768` total 143 MB — segments 88 MB (main segment
  78 MB + 9.9 MB), WAL 55 MB (write log, rotates/shrinks over time).
  Older collection `nse_equity_chunks`: 384 MB. Whole storage: 526 MB.
- Raw INT8 vectors alone: 12,208 x 768 bytes = ~9 MB. Total is higher
  because payload text, BM25 index, HNSW graph and WAL are included
  (~12 KB/point all-in, ~7 KB/point excluding WAL).
- Scale note: disk grows linearly (~140 MB per proof-week of documents
  at this size). RAM should stay small until point count reaches the
  millions, when the in-RAM HNSW graph becomes the main growth term.
