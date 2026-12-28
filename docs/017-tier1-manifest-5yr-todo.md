# F09.5 TODO — 5-Year Tier 1 Metadata Manifest Harvest & Audit

- [x] **T001:** Add `--chunk-days`, `--order`, `--checkpoint` resume, cookie refresh (`401`/`403` + periodic), and adaptive bisection (`--min-chunk-days`) to `scripts/fetch_nse_filings.py` + offline unit tests.
- [x] **T002:** Implement `scripts/audit_manifest.py` + offline unit tests.
- [x] **T003:** `IS_TESTING=1 uv run pytest -q` green; ruff on touched files.
- [ ] **T004:** [APPROVAL-GATED] Refresh universe → 1-week live probe → full 260-window harvest in `tmux` → offline triage → `eval/f09.5-manifest-audit.md`.
- [ ] **T005:** Record stage counts, failed/skipped windows, Dec-2026 slice in journal; PR to `main`.
