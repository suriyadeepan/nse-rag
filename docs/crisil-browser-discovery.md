# CRISIL Fix — Browser Discovery (Option 1)

Goal: find where CRISIL actually sends the real rating-rationale
document when a person opens the page. Static download gets only an
empty shell page. The real file must load through a hidden data
request (like India Ratings did).

## What we know already
- Page: `company-factsheet.html?prId=<id>` — example: prId 1515596.
- Direct PDF guesses (7 patterns) → all 404.
- Page code only shows payment requests. Full report may be paywalled.
- Listing API gives metadata only: heading, company, date. No document.

## The CRISIL issue in detail

### Symptom
- Every CRISIL file in the F10.2 week set fails download.
- Count: **116 of 116 CRISIL rows failed**, all with the same reason:
  `html_error_page`.
- No other source fails this way. NSE, CARE, SEBI (after the iframe
  fix) and India Ratings all download.

### Evidence (from the live probe + bulk run, 2026-12-29)
1. CRISIL links are not files. They are web pages:
   `company-factsheet.html?prId=<id>` (example: prId 1515596,
   "ODYSSEY 2026" for Svatantra Microfin Limited, 21 Dec 2026).
2. The page HTML contains **no document text**: a word count of the
   stripped page finds 0 mentions of the company or heading. It is a
   JavaScript shell (menus, login box, cookie text, captcha text).
3. The shell's text contains "Captcha validation failed" boilerplate,
   which trips the error-page check → `html_error_page`. Correct
   behaviour: the check refuses to pass off an empty shell as a document.
4. The shell links exactly **one** PDF: a sitewide generic file
   (SEBI industry-classification PDF). Probe 1 downloaded that wrong
   PDF twice; probe 2 caught it with the right-document check
   (`pdf_identity_ok`) and rejected it. Saving it would have put the
   wrong paper in the corpus 116 times.
5. CRISIL's own page says reports are obtained by emailing
   ratingdesk — and its code calls payment servlets
   (`/bin/crisil/validatePaymentCrrServlet`, `calculateTotalPrice`,
   `downloadPurchasedReportservlet`). Strong sign the full rationale
   is a **paid** product on this site.

### What was already tried (do not repeat)
- 7 guessed direct-PDF URL patterns from the listing `ratingFileName`
  (e.g. `ODYSSEY2026_December 21_ 2026_RR_411175`) → all 404.
- Site search / AEM asset APIs (`querybuilder.json`, `.infinity.json`)
  → blocked / 404.
- Every JavaScript bundle on the factsheet and listing pages:
  endpoints found are payment, login, industry lists — no free
  detail-data endpoint.
- Listing API (`ratingresultlisting.results.json`, `cmd=RR`) returns
  metadata only: heading, companyName, ratingDate, prId,
  ratingFileName. No abstract, no document body (`showAbstarct=0`).

### Impact
- F10.2 week set: 116 CRISIL rationales end as FAILED with reasons,
  listed in `eval/f10.2-download-audit.md` retry list.
- What we still hold: full metadata per rationale (heading, company,
  date, rating action) in the manifest from the listing API.
- Downstream: F10.3 content filtering simply has no CRISIL documents
  this week. Nothing is faked or mislabelled.

### Root cause (hypothesis)
CRISIL serves rationale documents through a JavaScript/paywall
factsheet, not a public file or free data API. Static fetching can
only ever get the shell. Fix requires either a hidden free data
request (browser discovery below) or accepting metadata-only.

### If browser discovery finds nothing
Record "paywalled" here with the date + screenshot/login prompt text,
close this issue, and keep CRISIL metadata-only. Revisit only if
CRISIL changes access.

## Steps (Chrome, ~30 min)
1. Open the example page in Chrome:
   `https://www.crisilratings.com/en/home/our-business/ratings/company-factsheet.html?prId=1515596`
2. Press `F12` (or Cmd+Option+I). Open the **Network** tab.
3. Tick **Preserve log**. In the filter box type `json` — this shows
   only data requests, hides pictures and scripts.
4. Reload the page (`Cmd+R`). Wait 10 seconds.
5. Look for the request that loads after reload:
   - Name looks like a data call (words like `rating`, `detail`,
     `factsheet`, `rationale`, `prId`, or ending in `.json`).
   - Click it → **Preview** tab shows the answer.
6. Success sign: Preview shows the company name / heading text, or a
   link ending in `.pdf`. Note that request's full URL + any numbers
   in it.
7. If nothing loads: clear the `json` filter, reload again, and look
   for any request whose size is bigger than 10 KB. Click the biggest
   one → Preview. Same success sign applies.
8. If the page asks you to log in / pay before showing anything:
   stop. That is the answer — CRISIL content is paywalled. Record
   that, do not pay or create an account.

## Report back these 5 things
1. Loaded or paywalled?
2. The data request URL (copy it exactly).
3. Does it need login? (yes/no)
4. One example from Preview (first ~200 characters).
5. If a PDF link: the PDF URL pattern (hide any private numbers).

## Then what
- Found a free data request → small code change in the downloader
  (same pattern as India Ratings API). Re-run only the failed CRISIL rows.
- Paywalled → CRISIL stays metadata-only. Retry list in
  `eval/f10.2-download-audit.md` is the final answer for CRISIL.

## Outcome (2026-12-29, resolved)
- Public factsheet page = current rating table + one-line rationale
  heading. Full rationale text is a paid report (₹5,000) — not public.
- Listing links go to `company-factsheet.<companyCode>.html` pages.
- Scripted fetches are captcha-blocked; user fetched all 114 company
  pages inside their logged-in Chrome (2 browser batches; first batch
  lost 13 pages to error stubs, retry batch recovered all 13).
- `scripts/import_crisil_factsheets.py` mapped pages to the 116 week
  rows: 114 downloaded_html (identity verified by heading match),
  2 skipped_dup (same company twice), 0 failed.
- Note: factsheet HTML includes hidden login-modal text containing
  "captcha", so this importer verifies by heading match, not the
  generic error-signature gate.
