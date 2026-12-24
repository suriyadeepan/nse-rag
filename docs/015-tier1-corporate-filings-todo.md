# F09.3 — Tier 1 Corporate Filings: TODO

- [x] T001 `universe.py` loader/lookups + tests
- [x] T002 `config/tier1_filters.json`, `triage.py`, manifest helpers + tests
- [x] T003 `scripts/sync_universe.py` + parser tests
- [x] T004 `scripts/fetch_bse_filings.py` (metadata only) + fixture tests
- [x] T005 `scripts/fetch_nse_filings.py` (announcements/RSS/results) + fixture tests
- [x] T006 `scripts/download_queued.py` + fixture tests
- [x] T007 CLI ingest `--limit`; embedder-space preflight (A006)
- [x] T008 `uv run pytest` green; ruff-equivalent sanity (no ruff in dev deps)
- [x] T009 Local live smoke (small window, ~5 symbols): harvest → triage →
      download → Qdrant ingest → filtered hybrid query with citations
- [x] T010 Journal close-out; converge; commit/push; PR merge on PASS
