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

## 2026-12-30 — Live demo week run (gates passed by operator approval)
- Operator approved live stage + reviewed Terraform plan (1 change: SSH SG CIDR 120.56.211.237→120.56.169.134/32, 0 add/0 destroy); applied, EC2 started, Qdrant autostart verified 12,208 pts.
- Pre-deploy snapshot `f104_chunks_768-...-2026-12-30-00-58-55-1.snapshot` (148,570,112 B) → S3 `pre-f106-deploy/f106-predeploy.snapshot` verified.
- Image `nse-rag:d773d19` built on PAIL, published ECR (digest f08232fa…), demo container `nse-rag-f106demo` loopback :18001 + `f106net`, Caddy proxy swapped 8000→18001 (backup `/etc/caddy/Caddyfile.f106demo-backup`); prod container untouched. Throwaway demo token generated on EC2 (env-file, deleted after start; token only in `~/.f106-demo-token` on Mac, 600).
- Live smoke (`/api/ingest`): 1-pt UUID point OK (12,208→12,209); found Qdrant rejects non-UUID ids with 500 → fixed to 400 in code (`947a25c`, not in deployed image; real ids UUIDv5 so pipeline unaffected). NOTE: first smoke "delete" hit Mac local Qdrant (same :6333), AWS point lingered until correctly deleted via EC2 tunnel — final exact count 14,126 confirmed, smoke scroll empty.
- Pipeline (caffeinated tmux, manifest backup `bak-f106-pre-ingest`): stage1 Gemma 1075 calls; stage2 downloads selected=558; stage3 content: keep=178, review=421, dup=6, drop=1 (of 606); stage4 chunk/embed: 178 docs, 1,918 chunks, 0 failed.
- Auto-upload v1 FAILED: Broken pipe on first 256-pt batch. Root cause: Caddy site-level `request_body max_size 64KiB` (413 for >64KiB; smoke 17KB passed). Even 32-pt (~470KB) failed pre-fix. Fix (EC2 Caddyfile, backup `Caddyfile.pref106ingest`): removed site-level limit; `@ingest` handle 16MB, generic handle keeps 64KiB. Verified: 200KB ingest passes (422 on dummy), query path still 413.
- Upload retry OK: client batches of 32 points (~0.47MB, ~14.3KB/pt), per-batch retries (`f106-upload` fix committed). Server log timing: 60 batches, 18.7s span, median 0.32s/batch (~10ms/pt). Result: 178 docs / 1,918 points upserted, AWS exact count 14,126 = 12,208 + 1,918.
- Manual queue: 193 PENDING, all `crisil_browser_import` (expected; browser snippet path). 421 content_review rows are agent-disposition work (F10.3 pattern), not user file review.
- NEXT: user demo Steps 1–5 (`docs/026-f106-user-demo.md`) — local `/man-job-queue` page, one CRISIL card end-to-end, then 5 `/ui` questions on new docs. Merge only on user happy. EC2 stays up until then.
- Agent-review wiring: `disposition_reviews_f103.py` (F10.3 A001: words>=1000 keep, <100 drop) now runs as orchestrator stage between content filter and chunk/embed (commit on branch). Demo-week REVIEW disposition: 413 dropped (<100 words, title-only shells), 7 kept (>=1000 words), 1 still review. Re-run: +7 docs, 211 chunks, uploaded; AWS 14,126 -> 14,337 exact.
- Demo container fix: first demo start missed `EMBEDDING_BASE_URL`/`EMBEDDING_MODEL` (defaults point at LAN PAIL 192.168.1.39) -> queries failed/hung in UI. Restarted demo container with OpenCode endpoint env; token rotated (new token only in Mac `~/.f106-demo-token`); live query verified 200 OK. Operator confirmed "demo works" at /ui.
- Merge gate still open: operator has not yet done manual-queue browser step (one CRISIL card) nor final happy confirmation. Do not merge until then (spec §7/R006).
