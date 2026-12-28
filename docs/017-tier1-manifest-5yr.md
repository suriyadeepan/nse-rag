# F09.5 Journal — 5-Year Tier 1 Metadata Manifest Harvest & Audit

## 2026-12-28 — Plan (pre-approval)

- Branch `feat/f09.5-tier1-manifest-5yr` cut from `main` @ `c55164a`. Source spec: `docs/feat/F09.5-manifest_5y.md`.
- Preflight: 123 tests pass offline; manifest has 7,614 F001 `exchange_circular` rows, 0 Tier 1 rows; triage touches `discovered` rows only, so F001 rows are safe by construction.
- Deviations from source spec, recorded for approval: (1) RSS skipped in historical chunked mode; (2) financial-results endpoint is probe-gated — current code passes no dates, so historical support is unverified; (3) live harvest (T004) is a separate approval gate after a 1-week probe.
- Decisions: A017.1–A017.4 in `docs/017-tier1-manifest-5yr-requirements.md`.

## 2026-12-28 — T001–T003 implemented (pending commit)

- `scripts/fetch_nse_filings.py`: `--chunk-days`, `--order`, `--checkpoint` JSONL resume; cookie re-seed on `401`/`403` (bounded, inside `_get_json`) + periodic refresh every 50 windows / 10 min; adaptive bisection on failure/timeout/`5xx` and on `rows >= 2000` cap warning down to `--min-chunk-days 1`, sub-windows checkpointed individually, parent only after both halves complete. RSS skipped in chunked mode; results endpoint only via `--include-results`.
- `scripts/audit_manifest.py` (new): read-only (SQLite `mode=ro`) — stage totals, queued `doc_type × year`, Dec-2026 slice, top-25 Reg 30 categories + filter reasons, official-URL %, chunk projection vs 2.0M cap. Smoke-run against the live manifest (7,614 rows) produced a correct report without mutating it.
- Tests: `tests/test_nse_fetch.py` (windowing, DD-MM-YYYY, resume, bisect-on-failure, min-size failure, row-cap bisect, periodic + auth cookie refresh) and `tests/test_audit_manifest.py`. Full suite: **138 passed** (`IS_TESTING=1 uv run pytest -q`). Ruff clean on new files; pre-existing baseline findings in `fetch_nse_filings.py` untouched.
- Recorded per approval: high first-pass Reg 30 queued share in the audit is expected/diagnostic, not a gate failure (R5a); filter tuning follows the audit.
- Next: T004 approval-gated live probe (1 week) before the full ~260-window harvest.
