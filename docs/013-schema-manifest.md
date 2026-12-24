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

## 2026-12-24 — Implementation + backfill smoke (real F001 corpus)
- `pydantic>=2.12,<3` pinned (resolved 2.12.5). `schema.py`, `manifest.py` (WAL), canonical node metadata, incremental builder (deterministic node ids, per-doc corpus rewrite + mark-after-persist, fail-hook crash seam), CLI `manifest init|backfill-legacy|stats` + `ingest --incremental` (accepts `--manifest` before or after subcommand).
- **Dedup revision (evidence-driven, supersedes plan A003):** first backfill marked 310 `skipped_dup` on title+date alone; audit showed 302/310 had different SHA-256 than their paired original (same generic NSE title+date, distinct circulars — all NSE source, 107 from 2025 / 203 from 2026, no older-file pattern). Rule tightened: duplicate only on shared ISIN dedup_key or byte-identical SHA-256. Regression test added (`test_no_false_dup_without_isin_or_same_content`).
- **Backfill smoke (final):** PDFs found=7,614; metadata records loaded=7,611; `indexed=7,548`, `downloaded=23`, `skipped_dup=43` (all 43 verified byte-identical SHA-256 to their original), discovered-extra=0. Reconciliation vs F001 baseline: 7,591 corpus-indexed documents include those 43 identical-content duplicate PDFs under distinct circular_ids (7,591-43=7,548 unique); downloaded=23 matches F001's 23 skipped (present on disk, absent from corpus, now pending for incremental). No counts forced equal across stages.
- Automated: full suite green (see below). Local embedding direction (qwen3-embedding-8b candidate / opencode go api online) recorded above as future-spec decision, not implemented here.

## 2026-12-24 — Close-out
- PR #11 merged to main (merge commit on main), CI Test green. All TODOs T001-T008 complete. Local manifest at data/index/manifest.sqlite3 (gitignored runtime data) retained. Instance/AWS untouched by F09.1.
