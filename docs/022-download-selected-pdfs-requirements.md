# F10.2 — Download Selected PDFs/HTML: Requirements

Source spec: `docs/feat/F10.2-download-selected-pdfs.md` (local). Approval: A001 = (a) KEEP only, 539 files. Web pages are OK content. Verify HTML content after download.

## Scope
- Download only F10.1 KEEP rows: `queued_download`, filing_date 2026-12-21..today(run day). REVIEW (293) never downloads in F10.2.
- Extend `scripts/download_queued.py`. No parallel manifest/downloader. No Gemma, chunking, embeddings, Qdrant, AWS.
- Direct PDF: `%PDF-` magic, 5KB-50MB (config), SHA-256, dup -> skipped_dup, downloaded only after validation. Resumable.
- Landing page (html/unknown): fetch page; exactly one official-host PDF link -> download it; none or many -> save page HTML as `<doc_id>.html` = success (downloaded_html in audit). Resolved PDF with bad magic -> save HTML, not FAILED.
- Hosts allowed: bseindia.com, nseindia.com/in, archives.nseindia.com, crisilratings.com, indiaratings.co.in, careratings.com, sebi.gov.in, icra.in (suffix match). Others -> FAILED, not fetched. 401/403 -> FAILED once, no hammering.
- Pacing: 2.5s/host +/-10% jitter (existing args). >20 min -> caffeinate.
- Preserve F10.1 filter_reason + classification history. Download writes status/sha/path/size/error + appends download metadata to raw_meta_json only.

## HTML verification (spec 5b, required before downloaded)
1. Re-read saved file from disk; recompute size+SHA, must match save-time values.
2. Extract text (strip script/style/tags); record word/char counts.
3. <50 words -> FAILED html_thin_content.
4. Error signatures (404/page not found/access denied/captcha/403 forbidden) -> FAILED html_error_page.
5. Right-document smoke check: normalized company/title-prefix in text = verified; partial title overlap = html_identity_unverified (still downloaded, flagged); clear mismatch with an expected name = FAILED html_wrong_document; no usable expected name = unverified (not a fail).
6. Bad encoding (mostly replacement chars) -> FAILED html_bad_encoding.

## Done when
- Offline tests pass (scope, hosts, landing fixtures, HTML good/thin/error/wrong fixtures, stubbed HTTP).
- Copy-proof + small live probe (>=5 direct PDFs + >=1 landing page each CRISIL/SEBI/India Ratings, HTML checks shown).
- Backup `manifest.sqlite3.bak-f102-pre-download`, then caffeinated bulk run.
- Audit `eval/f10.2-download-audit.md/.json`: every eligible row has an end state; F001 indexed stays 7,548; REVIEW reported separately, not downloaded.
