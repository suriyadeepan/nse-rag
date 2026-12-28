# F09.7 TODO — Tier 1 Pilot: 100 PDFs

- [x] T001: Backup real manifest; PAIL preflight (model_list).
- [x] T002: Pilot code: `--doc-ids` in classifier + downloader (pace 2.5s, jitter 10%), sample script, text-check script. Offline tests.
- [x] T003: Real narrow reset + re-triage; verify counts vs F09.6 copy proof (~92,630 Reg 30 queued).
- [x] T004: Select 100 sample (seed recorded); save lists.
- [x] T005: LIVE: Gemma ambiguous-only on sample Reg 30 (1-row smoke first, transport-error gate).
- [x] T006: LIVE: download sample keeps (tmux, paced); text check.
- [x] T007: Audit report `eval/f09.7-pilot-audit.md`; failure patterns; PAIL bug log if any.
- [ ] T008: Full tests + ruff; journal; PR; merge only after live report.
