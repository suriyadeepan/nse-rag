# F10.3 — Plan

1. `src/nse_rag/content_filter.py`: extraction (PDF/HTML), deterministic
   rules incl. KEEP lane, Gemma windows + aggregation (stub-friendly).
2. `scripts/filter_content_f103.py`: eligible-set from baseline backup,
   dispositions into `raw_meta_json` + append-only `classifications`,
   resumable, `--probe` sample mode on a manifest copy.
3. Offline tests `tests/test_f103_content.py` (fixtures, stubbed Gemma).
4. Copy-proof + live probe per tier x kind; decide KEEP-lane enablement
   by zero-false-keep evidence; record in journal.
5. Backup `bak-f103-pre-content`; caffeinated bulk run (tmux +
   `caffeinate -dimsu`); agent-dispositions REVIEW rows (A001=a).
6. Audit script `scripts/audit_content_f103.py` -> `eval/f10.3-content-audit.*`.
7. Journal, full suite, merge only after live success (no merge before).
