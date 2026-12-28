# F10.1 Journal — Three-Tier Metadata Filtering

## 2026-12-29 — Start
- Spec: `docs/feat/F10.1-metadata-filtering-3-tier.md`. Range 2026-12-21..today.
- Baseline (live query): manifest 1,022,435 rows. Week: Tier 1 blank-tier 2,706 (502 queued), Tier 2 769 (493 needs_review), Tier 3 24 discovered. Max filing_date 2026-12-28. F001 indexed 7,548.
- Approved: A001 today end date; A002 Tier 2 identity-REVIEW (no Gemma for names); A003 old DROP untouched; A004 Tier 3 chain counts once.
- Tier 2 note: issuer name sits in title prefix (e.g. "Popular Wheelers India Private Limited:Rating migrated..."), company_name is often null. Match must use title prefix + company_name.

## 2026-12-29 — Live week run done
- Copy-proof on `/tmp/f101-copy.sqlite3` first: counts reconciled, F001 7,548 unchanged. Live Gemma smoke on copy: 5 rows (1 KEEP, 1 DROP, 3 REVIEW), preflight model_list OK.
- Backup: `data/index/manifest.sqlite3.bak-f101-pre-triage` (1.7G). Real run in tmux under caffeinate.
- Range 2026-12-21..2026-12-29. Eligible 1,054. Deterministic: KEEP 217, DROP 26 (.zip), identity-REVIEW 490, Gemma queue 321.
- Gemma (PAIL, `gemma-4-e4b-it-ud-q4_k_xl`): KEEP 128, DROP 178, REVIEW 15. Calls 321, errors 6 (~1.9%, fail-closed to REVIEW), avg ~1.4s, max 2.57s. PAIL errors logged to `~/repo/pail/docs/pail-bugs.md`.
- Final candidates (queued_download): Tier 1 = 287, Tier 2 = 38, Tier 3 = 20. Total 345 for F10.2.
- REVIEW held out of download: Tier 1 = 11, Tier 2 identity = 490, Tier 3 = 4.
- Undated held out (never guessed): Tier 2 = 11,764, Tier 3 = 261, Tier 1 = 3.
- Tier 3 supersession pairs in week: 0 (no draft+final pair for same issuer this week). CARE latest-only gap stands.
- Projected chunks estimate ~1,600 vs ~1M cap — no risk.
- F001 indexed before/after: 7,548 / 7,548. Audit: `eval/f10.1-week-audit.md` + `.json`.
- Tests: 201 passed (`IS_TESTING=1 uv run pytest -q`). Ruff clean on touched files.

## 2026-12-29 — User rule: name-mismatch rows also go to Gemma
- Tier 2 rows whose company name does not match the universe are no longer parked at identity-REVIEW only.
- They now also go to Gemma for a relevance judgement. `identity_unresolved` stays in the recorded reason, so audit can separate them.
- Gemma failure or weak output still = REVIEW (fail closed). Never auto-DROP for unmatched name.
- Rule added to spec (`docs/feat/F10.1...`) and these docs. Not yet re-run: the 490 identity-REVIEW rows from the first week run still need a Gemma pass. Say go to run it.

## 2026-12-29 — Run 2: Gemma pass on 490 name-mismatch Tier 2 rows
- Code change: unmatched Tier 2 issuer now returns GEMMA bucket with reason `ambiguous:identity_unresolved` (was identity-REVIEW parked). Gemma filter_reason keeps `:identity_unresolved` suffix.
- Backup before run 2: `manifest.sqlite3.bak-f101-pre-gemma-identity`.
- Run 2 (tmux + caffeinate): eligible 777, Gemma calls 490 new (+128 skipped already-classified), errors 0, avg ~1.2s, max 3.6s.
- Of 490: KEEP 194, DROP 18, REVIEW 278 (212 generic_press_release + 66 credit_rating_action low-evidence).
- New candidate total: Tier 1 = 287, Tier 2 = 232 (38 matched + 194), Tier 3 = 20. **Total KEEP = 539.**
- REVIEW now: Tier 1 = 11, Tier 2 = 278, Tier 3 = 4 (total 293). F001 still 7,548 (see audit).
- Tests after change: 201 passed. Branch only — user said do not merge.
