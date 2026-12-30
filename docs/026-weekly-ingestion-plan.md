# F10.6 Plan — Automated Weekly Ingestion & AWS Upload

Branch: `feat/f10.6-ingest` from main `31e6b02`. Spec decisions A01–A05 approved.

## Steps
- P001 Docs: requirements/plan/todo/journal + demo guide `docs/026-f106-user-demo.md`; `.current` → F10.6.
- P002 Manual queue module `src/nse_rag/manual_queue.py`: `manual_jobs` table in manifest DB, categories with instruction templates, states PENDING→IN_PROGRESS→RESOLVED→RETRY→COMPLETED, idempotent create (open job per doc+category).
- P003 API (`src/nse_rag/api.py`): `POST /api/ingest` (Bearer, 768-dim validation, batched upsert via existing store client), `GET /man-job-queue` + `GET /api/manual-jobs` (enabled only with `NSE_MANUAL_QUEUE_PAGE=1`, loopback-intended local page, server-rendered cards with steps + copyable retry command).
- P004 Orchestrator `scripts/ingest_range_f106.py`: run/status/queue subcommands; stages call existing F10.1–F10.4 scripts by subprocess with range args; after download, FAILED rows in range → manual jobs; after chunk/embed, upload stage scrolls local Qdrant for indexed-not-uploaded docs, batches to `/api/ingest`, verifies remote count, marks `f106.uploaded` in raw_meta; audit `eval/f106-ingest-audit.{md,json}`.
- P005 Tests: queue unit tests, API tests (auth, dim validation, page rendering with fixture jobs, page off → 404), orchestrator range/queue CLI tests on temp manifest. Full suite + ruff.
- P006 Copy-proof probe on manifest copy (small sample) incl. one CRISIL/manual path; journal PAIL bugs if any.
- P007 Live demo week 2026-12-14..20 behind gates: EC2 spin-up needs operator-IP/SG check + A05 apply approval for image deploy; user runs `docs/026-f106-user-demo.md` Steps 1–5; 5 agent questions at `/ui`; merge ONLY on user "happy". STOP points: Terraform apply, headed demo.

## Rollback
Upload endpoint additive only — disable by reverting image; remote points for a bad run deletable by doc_id filter (existing store `delete_doc`); snapshot before deploy (F10.5 S3 pattern).

## Addendum 2026-12-30 — CRISIL title lane (operator decision)
- P008 `scripts/crisil_title_chunks_f106.py` runs after metadata filter, before download: CRISIL rows (source/title match) with company+rating signal in title → 1 chunk each (company — title (date)), local PAIL embed 768+L2, local Qdrant, marked f104 indexed kind=crisil_title; others dropped with recorded reason. `scan_failures` excludes CRISIL; open crisil manual jobs completed by the lane. Orchestrator stage order: filter → crisil_title → download → content → agent-review → chunk/embed → upload.
