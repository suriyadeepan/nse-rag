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
