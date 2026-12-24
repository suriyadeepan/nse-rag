# F09.3 — Tier 1 Corporate Filings: Plan

Decisions A001–A006: see requirements doc (operator-approved 2026-12-24).

## Pass 1 — foundations
- T001 `universe.py` + CSV loader (in-memory uniqueness checks; duplicate
  symbol/scrip mappings are ambiguous → lookup returns None).
- T002 `config/tier1_filters.json` + `triage.py` pure classifier
  (`classify_record` → status, doc_type, reason) + `map_doc_type` shared by
  harvesters; manifest helpers `records_by_status`, `find_by_sha256`,
  `update_metadata` (recomputes dedup_key when isin/doc_type resolved).
- T003 `sync_universe.py` parser (EQUITY_L columns, EQ/BE filter, effective-date
  header line the loader skips).

## Pass 2 — harvesters (metadata only)
- T004 `fetch_bse_filings.py`: paginated AnnSubCategoryGetData/w (YYYYMMDD),
  defensive field extraction, `bse:<NEWSID>` doc_ids, AttachLive URL,
  raw payload stored via `upsert_discovered(raw_meta=...)`.
- T005 `fetch_nse_filings.py`: announcements + RSS + results; cookie seed;
  `nse:<seq/id>` doc_ids; results gap (Jan–Feb 2025) printed as coverage note.
- Shared pacing/retries (≥2s/host sequential, ≤3 retries 429/5xx) via httpx.

## Pass 3 — download + ingest
- T006 `download_queued.py`: queued-only, host allowlist, AttachHis-on-404
  fallback for BSE, tmp-file + atomic rename, magic/size/SHA validation,
  `downloaded` / `skipped_dup` / `skipped_noise(size)` / `failed` transitions.
- T007 CLI `--limit` plumbing into both incremental builders
  (`pending_for_ingest(limit)` already supports it); embedder preflight
  `verify_embedder_space` called in Qdrant incremental builder before the loop.

## Pass 4 — verification
- T008 fixture tests for universe, triage, BSE/NSE parsing/pagination,
  downloader (retries, checksum, pacing=0 in tests, invalid PDF, resume),
  CLI --limit, preflight mismatch. `uv run pytest`.
- T009 local live smoke: small window harvest → triage stats → download ~50 →
  Qdrant incremental ingest `--backend qdrant --limit` → filtered hybrid query
  with citations. Record real counts; never claim unmeasured coverage.
- T010 journal close-out + commit/push per TODO (convergence gate before merge).
