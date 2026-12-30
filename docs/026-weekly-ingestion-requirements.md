# F10.6 Requirements — Automated Weekly Ingestion & AWS Upload

Spec: `docs/feat/F10.6-automated-weekly-ingestion.md` (A01–A05 approved 2026-12-30).
Demo guide: `docs/026-f106-user-demo.md`.

- R001 One command ingests a `--start/--end` or `--week` range end-to-end (F10.1 filter → F10.2 download → F10.3 content → F10.4 chunk/embed → AWS upload), resumable, skip-done.
- R001.1 Never re-judge decided rows silently; never download all queued rows (scope required); undated held out.
- R002 Manual queue in same SQLite manifest; failures create PENDING jobs with plain-English spoon-feed steps + copy-paste retry command. Agent disposes REVIEW itself; user never reviews files.
- R002.1 Local-only `/man-job-queue` page (and `/api/manual-jobs` JSON) lists jobs browser-readable; resolve via CLI retry, not browser clicks.
- R003 AWS upload via authenticated `POST /api/ingest` on existing app into private Qdrant `f104_chunks_768`; batches, idempotent UUIDv5 IDs, verified counts before marking uploaded. Qdrant 6333 never public.
- R004 Embeddings local PAIL 768+L2 for docs; OpenCode 768 for queries only; cost/counts logged.
- R005 F001 circulars separate and untouched; existing 12,208 points preserved; 0 circulars in AWS collection.
- R006 Merge gate: user manually runs demo (`docs/026-f106-user-demo.md` Steps 1–5) and says happy. No merge before.
- R007 Infra applies need reviewed Terraform plan + explicit approval (A05). Tests offline/credential-free.
