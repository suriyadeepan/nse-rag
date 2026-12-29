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
