# F09.7 Journal — Tier 1 Pilot: 100 PDFs

Durable history only. Task status lives in `019-tier1-pilot-todo.md`.

## 2026-12-28
- Spec `docs/feat/F09.7-T1-pilot-100pdfs.md` approved by user: real reset YES, pilot code YES.
- User added hard rule: whole 100 live test BEFORE merge (F09.6 lesson).

## 2026-12-28 — Live pilot done (before merge, per user rule)
- Backup `manifest.sqlite3.bak-f097-pre-reset`. Real narrow reset: 330,300 rows. Queued Reg 30 = 92,633 (copy proof ~92,630, match).
- PAIL preflight + 1-row smoke OK (REVIEW, no transport error, 3.8s cold). Full Gemma on 20 doubtful sample rows: keep 3, drop 6, review 11, errors 0.
- Sample seed 20261228 (`eval/f09.7-sample.json`): 20/20/20/40.
- Download keep-only (83): 82 downloaded, 1 failed (.zip link, refused by PDF check), 0 dup. Paced 2.5s +/-10%, 243s.
- Text check: 81/82 readable. 1 scanned-image PDF needs OCR later.
- Findings: "presentations" mostly meet notices (mapping pollution); 11 REVIEW need human check. Full report: `eval/f09.7-pilot-audit.md` (+JSON).
- Tests: 155 passed. Ruff clean on new files except intentional broad-except in text check (records per-file error). Pre-existing lint in `download_queued.py` untouched.

- Merged via PR #18 after live pilot + green CI.

## 2026-12-28 — Review rule corrected
- User: no human eye, ever. The 11 REVIEW rows are agent-review work, not user work. When needed, the agent downloads/reads those PDFs and records keep/drop with reasons itself. Rule saved in `AGENTS.md` (No human file review).

## Learnings (2026-12-28 pilot)

### Reset and triage
- Narrow reset on the real manifest behaved exactly as the F09.6 copy proof predicted: 330,300 queued Reg 30 rows reset, 237,650 dropped as noise, 92,650 re-queued, final Reg 30 queued 92,633 (3 of the re-queued were later Gemma drops/reviews in the pilot sample... counts verified in `eval/f09.7-pilot-audit.json`). Copy-proof-first works: prove on a copy, then real run matches.
- Re-triage of 330,300 rows took 60 s. No manual fix needed.
- Backups worth keeping: `manifest.sqlite3.bak-f096` (pre-reset old state) and `manifest.sqlite3.bak-f097-pre-reset` (state right before the real reset).

### Gemma via PAIL (live)
- Preflight matters and is cheap: `--list-models` showed the model, and a 1-row smoke passed before the full run. No PAIL bug this run; nothing added to `~/repo/pail/docs/pail-bugs.md`.
- First call is slow (model wake-up, ~3.8 s), later calls ~1.1 s average. Budget latency stats with the cold call included, or warm up first.
- Fail-closed REVIEW worked as designed: 11 of 20 doubtful rows came back REVIEW (not keep, not drop), mostly generic titles ("Outcome of Board Meeting", "General Updates", "Updates") with no clear event or amount in metadata. Confidence threshold is doing its job; raising keep-rate by lowering it would silently pass weak rows — do not.
- Gemma DROP reasons were readable and sane (price/volume clarifications, routine notices). Evidence text is worth keeping in the audit JSON.
- REVIEW rows must never reach the downloader. Audit confirmed: 0 REVIEW rows downloaded.

### Download (first live run)
- 82 of 83 keep-files downloaded in 243 s at 2.5 s +/-10% pacing, sequential. Errors: 1.
- The one failure was a `.zip` recording link, not a PDF. The PDF magic check refused it correctly. Lesson: filter out non-PDF links (`.zip`) at selection time, or treat zip filings as a separate handling path. Do not loosen the magic check.
- Zero duplicates in the pilot. Duplicate detection by SHA-256 held.
- Output buffering hides per-file progress when redirected to a log file. For long runs, progress must be checked via DB status counts or file count, not the log tail.

### Text extraction
- PyMuPDF (`fitz`, already a project dependency) opened all 82 downloaded PDFs. 81 had a text layer; median chars: transcript 50,372, financial_result 29,524, reg30_event 2,687, investor_presentation 1,766.
- 1 financial_result PDF is a scanned image (1 page, 1 image, 0 text chars). It needs OCR. Text check must report chars/pages per file so these are visible, not silent.
- Text check of 100 rows took 6 s. Cheap enough to run after every download batch.

### Data quality findings
- `investor_presentation` label is polluted: 15 of 20 sampled rows were "Analysts/Institutional Investor Meet/Con. Call Updates". First-page check of downloaded ones: only 3 looked like real decks, 6 schedule/intimation notices, 10 other short notices. Exchange mapping puts meeting notices under presentations. Any future presentation-based selection must tighten this mapping or verify by content, not label.
- Transcripts are the cleanest type: 20/20 downloaded, 20/20 readable, long texts.
- Official-host check passed for all downloaded files; the `.zip` failure was a content-type problem, not a host problem.

### Process
- Live-before-merge gate worked: the full 100 run found real issues (zip links, scanned PDFs, label pollution) that offline tests cannot see. Keep this gate for any future live-path change.
- User rule (2026-12-28): no human file review, ever. REVIEW/uncertain files are agent-review work: agent downloads, reads PDF text, records keep/drop with reasons. Saved in `AGENTS.md`.
- Runtime headroom is large: pilot live stages took ~7 min total vs 60 min limit. Bulk runs will be pacing-bound (2.5 s/file), not compute-bound.
