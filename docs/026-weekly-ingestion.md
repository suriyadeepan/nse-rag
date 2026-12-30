# F10.6 Journal — Automated Weekly Ingestion & AWS Upload

## 2026-12-30 — Start
- Spec `docs/feat/F10.6-automated-weekly-ingestion.md` updated from F10.1–F10.5 journals + `docs/journal.md`; A01–A05 approved by user ("yes to A01-05"), then `$autopilot docs/feat/F10.6`.
- Branch `feat/f10.6-ingest` from main `31e6b02`. Pre-existing dirty tree (eval logs, `data/pdfs/`, `docs/user/` ignored) left untouched; stage only F10.6 files.
- Demo guide written first: `docs/026-f106-user-demo.md` (Steps 1–5; Step 5 `/ui` acceptance = merge gate, no merge before user happy).

## 2026-12-30 — Build done (offline), live demo gated
- `manual_queue.py`: `manual_jobs` table in same manifest DB, 9 spoon-feed categories, idempotent create, PENDING→IN_PROGRESS→RESOLVED→RETRY→COMPLETED.
- `api.py`: `POST /api/ingest` (Bearer, 768-dim check, batched upsert), `GET /man-job-queue` + `/api/manual-jobs` (404 unless `NSE_MANUAL_QUEUE_PAGE=1`; server-rendered cards, steps, Copy button, safe source links). `qdrant_store.upsert_points` (dim-validated, 256 batches).
- `scripts/ingest_range_f106.py`: run (`--start/--end`/`--week`, stages = existing F10.1–F10.4 scripts, then failure scan → manual jobs, optional AWS upload with count check), `status`, `queue list/show/retry/retry-ready/resolve`; audit `eval/f106-ingest-audit.{md,json}`.
- Tests: 6 new in `tests/test_manual_queue_f106.py`; full suite **250 passed** (`IS_TESTING=1 uv run pytest -q`). Ruff: new files clean; `api.py`/`qdrant_store.py` errors identical to main baseline (10 pre-existing).
- Copy-proof probe on manifest copy: demo week 2026-12-14..20 eligible=1329, deterministic KEEP=235/DROP=19/GEMMA queue=1075 (dry, skip-gemma); real manifest in-range: queued_download=606, needs_review=612. Failure scan on copy: 0 jobs in range. Copy deleted.
- NEXT (gated): live demo week needs EC2 spin-up + image deploy with reviewed Terraform plan approval (A05), then user demo Steps 1–5 (`docs/026-f106-user-demo.md`); merge only on user happy.
