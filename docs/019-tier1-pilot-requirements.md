# F09.7 Requirements — Tier 1 Pilot: 100 PDFs

Source spec: `docs/feat/F09.7-T1-pilot-100pdfs.md` (updated with F09.6 learnings).
Approved by user 2026-12-28: real-manifest narrow reset YES; small pilot code YES; full 100 live test before merge YES.

## Goal
Prove the full chain live on 100 real PDFs: deterministic filter -> ambiguous-only Gemma (PAIL) -> download keep only -> PDF check -> text check -> report.

## Sample
20 transcript, 20 investor_presentation, 20 financial_result, 40 reg30_event. Stratified random, seed recorded. Reg 30 sample mixes obvious (hard-keep) and ambiguous (Gemma) cases.

## Rules
- Real manifest reset first: fresh backup, narrow reset only (queued Reg 30), re-triage, verify near 92,630 Reg 30 queued.
- PAIL preflight before live run: model listed, registry errors empty, 1-row smoke with no transport error.
- Only ambiguous Reg 30 rows go to Gemma. Hard-keep rows never sent.
- Download only queued rows in the sample. Pacing 2.5s +/-10% jitter. Official hosts only.
- PDF check: magic bytes, size bounds, SHA-256, duplicate check (existing downloader).
- Text check: PyMuPDF extracts text; record chars/pages per file. No embeddings, no Qdrant.
- REVIEW rows stay needs_review. They are not downloaded.
- Any PAIL bug: append to `~/repo/pail/docs/pail-bugs.md` same day.
- Live 100 run must finish (or fail safely with full report) BEFORE merge. No merge on offline tests alone.

## Non-goals
Bulk 5-year download. Tier 2/3. Embeddings/Qdrant. EC2/Terraform. Production-wide Gemma on.
