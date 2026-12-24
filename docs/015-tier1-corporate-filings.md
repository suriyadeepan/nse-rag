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

## 2026-12-24 — live smoke T009 (small window, smoke manifest /tmp/f093-smoke.sqlite3)
- Universe sync: EQUITY_L default moved to archives.nseindia.com (nseindia.in
  path 404 live); **2,630 entries** written (EQ/BE), effective 2026-12-24.
- BSE harvest: **403 Akamai Access Denied** from this network even via curl
  with cookies/homepage seed — recorded as source-access limitation, not a
  code pass. Fixture tests cover BSE parsing/pagination.
- NSE harvest (2026-12-22..24, results skipped): announcements 1,075 +
  RSS 301 = 1,376 inserted, 0 dup.
- Triage: queued_download 594 (reg30 548, presentation 38, results 7,
  transcript 1), skipped_noise 782 -> measured drop 57% (hypothesis was
  70-85%; rules NOT tuned to hit it).
- Download: 30/30 first-window + 14 diverse picks (1 transcript LTF,
  7 financial_result, 6+3 investor_presentation incl. retries) = **44 PDFs**,
  all downloaded valid (magic/size/SHA), 0 failed.
- Qdrant ingest: --backend qdrant --incremental --limit 44 -> pending=44,
  indexed=44, failed=0, **446 chunks**. A006 preflight probe passed (1536).
- Query smoke: hybrid, symbol=LTF, doc_type=transcript -> results from new
  doc nse:106894305 with real 1-based PDF pages (p.9, p.10 of 51). PASS.
- RSS pubDate RFC-2822 parsing fixed during smoke (was undated path).
- Smoke manifest/PDFs are local artifacts (data/raw/, data/reference/
  gitignored 2026-12-24; regenerate via sync_universe.py).

## Close-out (2026-12-24)
- Merged via PR #13 (merge commit b1fae88); CI Test green on both commits.
- Follow-ups: BSE API 403 from this network (retry live harvest elsewhere /
  with browser session); reg30 materiality keywords are broad (548/594 queued
  in smoke) — review before any bulk run; bulk harvest/download/ingest of the
  queued backlog is an operator-run step, not done here.
