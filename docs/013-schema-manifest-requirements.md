# F09.1 — Unified Document Schema & SQLite Ingestion Manifest — Requirements

Source spec: `docs/feat/F09.1-schema-and-manifest.md` (not committed).

## Requirements
- **R001 Schema** (`src/nse_rag/schema.py`): Pydantic v2 `DocumentMetadata` (`extra="ignore"`), enums `DocType` (12 values), `SourceSystem` (8), `IngestStatus` (8); ISIN `^IN[A-Z0-9]{10}$` normalized uppercase; symbol uppercase; `filing_date` ISO date, never inferred; legacy adapter `from_legacy_circular_json` maps F001 JSON -> `exchange_circular`/`exchangecirculars`, preserves `legacy_circular_id`, **drops legacy `page`**.
- **R002 Manifest ledger** (`src/nse_rag/manifest.py`): SQLite WAL at `data/index/manifest.sqlite3`, schema/indexes per spec §4; idempotent `upsert_discovered` (existing `doc_id` or `dedup_key` collision -> `skipped_dup`), atomic `mark_status`, `pending_for_ingest` (status `downloaded`, or `indexed` with on-disk SHA-256 changed), `stats()` grouped by `(doc_type,status)`.
- **R003 Incremental ingest**: `ingest --incremental --manifest ...` embeds only pending docs, resumable after crash; marks `indexed` only after vector+node persistence succeeds. Existing full-rebuild `ingest` unchanged.
- **R004 CLI**: `manifest init|backfill-legacy|stats`; backfill imports F001 corpus without re-embedding.
- **R005 Node metadata**: canonical schema fields persisted on TextNodes alongside existing F001 fields (answers/citations unchanged).
- **R006 Dependency**: declare `pydantic>=2.12,<3` directly (installed resolved version is 2.12.5 — verified); no other new dependencies; stdlib sqlite3.

## Invariants
1. `page_number` stays 1-based PyMuPDF page; legacy `page` never stored/cited.
2. Fail-closed parity: `indexed` only after persistence succeeds.
3. Stage-count honesty: stats never collapse distinct stages. F001 baseline: 7,614 PDFs / 7,612 JSONs / 7,611 loaded / 7,591 indexed / 23 skipped — backfill differences must be explained, not forced equal.

## Acceptance criteria
- `IS_TESTING=1 uv run pytest -q` green incl. new `test_schema.py`, `test_manifest.py`, `test_ingest_inc.py` (WAL, idempotent upsert, dedup collision, sha-change detection, incremental 3-PDF skip/modify/crash-resume).
- Local smoke: `manifest backfill-legacy` + `stats` on real F001 corpus, output recorded in journal.
- Existing 57 tests unchanged-green; no Qdrant/scraper/table/Batch changes (F09.2+ non-goals).

## Deviations from spec (AGENTS.md wins)
- Branch: spec `feat/f09.1-schema-manifest` (28 chars) exceeds 20-char limit -> `feat/schema-manifest`.
- Doc numbering: spec `009.1-...` collides with existing `009-*` -> sequential `013-*` per repo convention.
