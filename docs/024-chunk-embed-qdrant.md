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
