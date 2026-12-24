# F09.3 — Tier 1 Corporate Filings: Journal

## 2026-12-24 — kickoff
- Spec: `docs/feat/F09.3-tier1-corporate-filings.md`. Branch `feat/tier1-filings`.
- Preflight: main @ c9200fd, 87 tests pass, clean except ignored `docs/user/`.
- Operator decisions A001–A006 recorded in requirements doc (universe ~2,000
  accepted; BSE-first harvest; fail-closed ISIN; Jan–Feb 2025 results gap
  accepted; `--limit` added; embedder preflight).

## Evidence log
(implementation, tests, live smoke recorded here as they happen)

## 2026-12-24 — implementation (T001-T008)
- `universe.py` (unique-only lookups, fail-closed), `triage.py` + `config/tier1_filters.json`
  (universe/noise/size/materiality rules, reasons persisted), manifest helpers
  `records_by_status` / `find_by_sha256` / `update_metadata` / `set_local_path`.
- Harvesters metadata-only: `fetch_bse_filings.py` (paginated, AttachLive) BEFORE
  `fetch_nse_filings.py` (announcements/RSS/results, DD-MM-YYYY->ISO) per A002.
- `download_queued.py`: queued-only, host allowlist, AttachHis-on-404, magic/size/SHA
  validation, byte-identical -> skipped_dup, resumable.
- `sync_universe.py`: EQUITY_L EQ/BE parser + effective-date header.
- CLI ingest `--limit` (documents) both backends; A006 `verify_embedder_space`
  preflight in Qdrant builder (model via EMBEDDING_EXPECTED_MODEL, dim probe 1536).
- httpx>=0.28,<1 declared direct (uv.lock already 0.28.1).
- Tests: 102 passed (87 existing + 15 new fixture tests, no network/keys).
