# F09.5 Plan — 5-Year Tier 1 Metadata Manifest Harvest & Audit

Requirements: `docs/017-tier1-manifest-5yr-requirements.md`. Zero new dependencies; zero schema migrations; no UI.

## Audit findings (main @ c55164a)

- `scripts/fetch_nse_filings.py` (221 lines): single `--from-date/--to-date` call, no chunking/checkpoint. `fetch_announcements` already formats `DD-MM-YYYY`; `_get_json` retries 429/5xx (4 attempts, backoff). `fetch_results` takes **no dates** (current `Quarterly` only) — historical behaviour unverified. `fetch_rss` is point-in-time only.
- `scripts/fetch_bse_filings.py`: has `daterange_chunks(from, to, chunk_days=7)` to copy.
- `src/nse_rag/triage.py::run_triage` processes only `DISCOVERED` rows → F001 circulars (`indexed`/`downloaded`) are untouched by construction.
- `manifest.sqlite3` today: 7,614 `documents` rows, all `exchange_circular` (7,548 indexed, 23 downloaded, 43 skipped_dup); no Tier 1 rows yet. Columns needed by the audit (`doc_type`, `status`, `filter_reason`, `filing_date`, `category`, `source_url`, `chunk_count`) all exist.
- Tests: 123 passing offline (`IS_TESTING=1 uv run pytest -q`). `data/reference/` and `data/index/` are gitignored; `eval/` at repo root is the audit-output home.

## Tasks

- **T001** `fetch_nse_filings.py`: add `daterange_chunks` (7d windows), `--chunk-days`, `--order asc|desc`, `--checkpoint <jsonl>` (load completed windows at start, append `{"from":…,"to":…}` after each successful window, skip completed). In chunked mode skip RSS; results endpoint only when probe-validated (flag `--include-results` default off until then). Resilience: re-seed cookies on `401`/`403` (bounded) and every 50 windows / 10 min; adaptive bisection of failed/capped (`rows >= 2000`) windows down to `--min-chunk-days 1`, checkpointing sub-windows, parent only when both halves complete. Unit tests in `tests/test_nse_fetch.py`: window splitting, DD-MM-YYYY params, resume skips completed windows, failed window not checkpointed, bisect-on-failure, cookie-refresh hook.
- **T002** `scripts/audit_manifest.py`: read-only SQL aggregations over `documents`; Markdown report + JSON to stdout. Tests `tests/test_audit_manifest.py` against a temp SQLite manifest.
- **T003** Full offline suite green; ruff on new/changed files only.
- **T004 (approval-gated)** Refresh universe; 1-week live probe (latest week, desc) → report rows/minutes; then full 260-window run in `tmux` with checkpoint; offline triage; audit to `eval/f09.5-manifest-audit.md`.
- **T005** Journal the exact counts, failed/skipped windows and Dec-2026 slice; PR to `main`.

## Risks / unknowns

- Announcements API may truncate a 7-day market-wide window (row cap / pagination) — the 1-week probe measures this; in-run mitigation is adaptive bisection (`rows >= 2000` warning → bisect to `--min-chunk-days 1`), and if truncation persists at 1 day the probe reports it before any full run.
- NSE anti-bot (403) mid-run: cookies re-seeded on `401`/`403` and periodically (50 windows / 10 min); if still failing, the window bisects, and at 1 day is reported failed — checkpoint preserves all progress for resume.
- High first-pass Reg 30 share in the audit is expected (diagnostic, not a gate failure); `tier1_filters.json` tuning follows the audit, before F10 downloads.
- Runtime estimate: ~260 windows × (1–3 requests × 2.5s pacing +10% jitter + latency) ≈ 50–90 min unattended.
