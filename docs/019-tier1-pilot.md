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
