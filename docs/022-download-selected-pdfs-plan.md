# F10.2 — Plan (approved 2026-12-29, A001=a KEEP only)

1. Extend `scripts/download_queued.py`: official hosts + Tier2/3, scoped selection (--start/--end required, or --doc-ids), landing-page resolution, HTML save, HTML verification (5b), 401/403 fail-fast, raw_meta append via new `Manifest.append_raw_meta`.
2. Tests `tests/test_f102_download.py` offline, stubbed HTTP.
3. Copy-proof on manifest copy + live probe; fix bugs (log PAIL bugs to ~/repo/pail/docs/pail-bugs.md if any).
4. Backup real manifest, caffeinated bulk run (tmux), progress from DB counts.
5. Audit script `scripts/audit_download_f102.py` -> eval/f10.2-download-audit.{md,json}. Journal + merge only after live success.
