# F10.3 — Content Filtering Requirements (PDF + HTML, 3 tiers)

Canonical spec: approved F10.3 decisions A001=(a) agent dispositions REVIEW
by reading text itself (never bother user); A002=(b) narrow deterministic
KEEP lane, all checks must pass, enabled only if probe shows zero false keeps.

- Input: F10.2 eligible set (window 2026-12-21..2026-12-29, from
  `manifest.sqlite3.bak-f102-pre-download` queued rows): 529 downloaded
  (299 PDF + 230 HTML) classified; 10 `skipped_dup` -> `excluded_dup`;
  F10.1 REVIEW 293 untouched. Download `status` never changes.
- Extraction: PDF via PyMuPDF, HTML via tag-strip (script/style dropped).
  Record words/pages. Empty/image-only/corrupt -> REVIEW, never silent DROP.
- Deterministic rules tier/kind-aware: CRISIL thin-structured (rating table
  + heading) is not noise; SEBI thin landing -> REVIEW unless chrome proven;
  DROP needs positive noise evidence; every rule reason recorded.
- KEEP lane (all checks): Tier1 financial_result PDF (>2000 words + company
  in text + money numbers + result words + no junk signature); India Ratings
  HTML (>1000 words + issuer + rating verb + analyst/disclaimer); CARE/SEBI
  PDF (>500 words + title keywords + company mention + rating/circular words).
  Failing any check -> Gemma. Lane off unless probe proves zero false keeps.
- Gemma (PAIL `gemma-4-e4b-it-ud-q4_k_xl`): text windows across whole doc
  (begin/middle/end for long docs, never page 1 only), conservative
  aggregation (mixed/error -> REVIEW), fail-closed on error/malformed.
  Append-only classification rows + latency. CRISIL prompt knows thin shape.
- Storage: one disposition per doc in `raw_meta_json` content fields
  (`content_keep/drop/review`, `excluded_dup`) + append-only classifications.
  Never overwrite F10.1 `filter_reason`, F10.2 download fields/status.
  Resumable: rows with a disposition are never re-classified.
- Gates: live probe on manifest copy per tier x kind -> backup
  `bak-f103-pre-content` -> caffeinated bulk run (>20 min rule).
- No chunking/embeddings/Qdrant/downloads. Tests offline, Gemma stubbed.
  Full suite `IS_TESTING=1 uv run pytest -q`. F001 stays 7,548.
- Audit `eval/f10.3-content-audit.md/.json` by tier x type x kind.
