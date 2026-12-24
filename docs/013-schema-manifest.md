# F09.1 — Unified Document Schema & SQLite Ingestion Manifest — Journal

## 2026-12-24 — Planning
- Spec `docs/feat/F09.1-schema-and-manifest.md` read in full. Baseline verified locally: 7,614 PDFs, 7,612 metadata JSONs, `data/index/nodes.jsonl` present; pydantic 2.12.5 already resolved.
- AGENTS.md deviations from spec literals: branch `feat/schema-manifest` (<=20 chars), docs numbered `013-*` (next sequential; `009.1` would collide with existing 009).
- Untracked file exists under `docs/user/` — ignored entirely per AGENTS.md (not read/staged/committed).
- Decisions A001-A005 in plan. Awaiting group approval.

## 2026-12-24 — Operator decision (future specs, NOT F09.1 scope)
- Plan approved by operator.
- **Embedding direction:** move away from OpenAI embeddings (per-call cost) to a **local embedding model** for converting chunks to vectors during offline ingestion. Current candidate: **qwen3-embedding-8b** (candidate only — not yet evaluated/adopted; compatibility, dimension, hardware and quality vs `text-embedding-3-small` unverified).
- **Online path:** call the same model via the **opencode go api** instead of OpenAI.
- F09.1 keeps using the existing `_embedding_model()` default (`text-embedding-3-small`) so the current index stays consistent; the migration belongs to a later spec (likely alongside/after F09.2 Qdrant), which must re-embed the corpus and re-verify retrieval quality before cutover. No code in F09.1 changes embedding providers.
