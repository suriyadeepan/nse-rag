# F10.2 Journal — Download Selected PDFs/HTML

## 2026-12-29 — Start
- Branch `feat/f10.2-download-selected-pdfs` from main `902caa9`.
- A001 decided by user: (a) KEEP only (539). REVIEW 293 stays parked.
- Live baseline check: week queued=539 (Tier1 287 direct NSE PDFs, CRISIL 116 html, India Ratings 106 unknown, SEBI 20 html, CARE 9 pdf). Only 297 direct .pdf URLs. F001 indexed=7,548.
- User rules baked in: web page saved as HTML is OK content; verify HTML content after download (spec 5b).

## 2026-12-29 — Probe findings (copy-proof, 11 docs, live)
- Probe 1 bugs found: (1) CRISIL detail pages link ONE generic sitewide PDF (SEBI industry classification) — downloader saved the wrong PDF twice (second = dup). (2) India Ratings detail = JS shell, 11 words -> html_thin_content.
- Fix 1: `pdf_identity_ok` — landing-resolved PDFs must text-match expected company/title (PyMuPDF first pages); mismatch falls back to saving HTML.
- Fix 2: India Ratings official detail API `GET /pressReleases/GetPressreleaseData?pressReleaseId=<id>` returns full press-release HTML fields unauthenticated. Downloader composes the document HTML from it (`source_api` recorded). Live: 3,136 and 1,316 words, identity verified.
- Probe 2: 9 downloaded (5 NSE PDFs, 2 India Ratings HTML, SEBI 1 PDF + 1 HTML 52 words), CRISIL 2 honestly FAILED `html_error_page` (shell page, captcha text; generic PDF rejected). CRISIL detail is a JS/paywall shell — static fetch has no document text. Expected: most of 116 CRISIL week rows fail with reason + retry list. Separate later API/browser discovery if CRISIL content is wanted; never claim it downloaded.
- Tests: 216 passed (`IS_TESTING=1 uv run pytest -q`). New: `tests/test_f102_download.py` (15 tests).

## 2026-12-29 — Bulk run + SEBI iframe fix + audit
- Bulk run (caffeinated, tmux): 409 downloaded, 8 skipped_dup, 122 failed.
- Live bug found mid-run: SEBI final-offer pages embed the PDF in an
  `<iframe src='.../web/?file=...pdf'>`, not an `<a href>`. 6 SEBI rows
  failed `html_thin_content` (49-word shell). Fixed `extract_pdf_links`
  (href + iframe/file= PDF URLs) + regression test; re-queued only those
  6 rows and re-ran: 6/6 downloaded.
- Final audit (`eval/f10.2-download-audit.md/.json`, baseline = pre-download
  backup): eligible 539 = downloaded PDF 299 + downloaded_html 116 +
  skipped_dup 8 + FAILED 116. Every row has an end state; still_queued=0.
  - Tier1: 287 KEEP -> 280 PDF + 7 dup (financial_result 13+1dup, reg30 253+7dup, investor_presentation 9, transcript 4) + annual_report 1 (tier2 NSE).
  - Tier2: CARE 9/9 PDF, India Ratings 106/106 HTML via detail API (all identity-verified, median 2,550 words), CRISIL 0/116 (all `html_error_page`).
  - Tier3: SEBI 20/20 (10 PDF + 10 HTML; 8 `sebi_order` HTML identity-unverified by design — no company name to match, not a failure).
  - Bytes downloaded: 423,380,958. F001 indexed unchanged: 7,548. REVIEW in range: 293, none downloaded (A001=a).
- CRISIL: detailed issue + browser-discovery steps in
  `docs/crisil-browser-discovery.md`. Scripted requests now hit a
  captcha page; a user login token alone does not bypass it via curl
  (tested Bearer/raw/cookie — same captcha page as no-token).
- Audit lesson: dup rows lose their F10.1 keep `filter_reason`
  (overwritten with `dup_of:<id>`), so the audit defines the keep set
  from the pre-download backup, not current reasons.

## 2026-12-29 — CRISIL follow-up (browser factsheets)
- User decision: do not merge until CRISIL resolved.
- Discovery (user Chrome + DevTools): listing links point to
  `company-factsheet.<companyCode>.html`; public page = rating table +
  one-line rationale heading; full report is paid (₹5,000). Scripted
  clients are captcha-blocked; user token via curl also captcha page.
- User fetched 114 company pages in logged-in Chrome (batch 1: 101 good,
  13 error stubs; batch 2 retry: 13/13). Imported via
  `scripts/import_crisil_factsheets.py` with heading-match verification:
  114 downloaded_html (verified), 2 skipped_dup, 0 CRISIL failed.
- Final audit: 539 = 299 PDF + 230 HTML (India Ratings 106 + SEBI 10 +
  CRISIL 114) + 10 skipped_dup + 0 failed. F001 indexed 7,548.
