# BSE Annual Reports — Status Report (F09.8 source #6)

Date: 2026-12-28 · Branch: `feat/f09.8-t2t3` · Status: **NOT STARTED — blocked on access**

## TL;DR

- The real BSE annual-reports API is found and the harvester code is built and tested offline.
- Nothing has been collected yet. Two blockers remain: (1) BSE's API server returns `403` for this IP, (2) we have no list of BSE scrip codes to query with.
- Both blockers are recorded here with evidence. No completeness is claimed.

## What we found (API discovery)

The public page `https://www.bseindia.com/corporates/historicalannualreport` is an Angular shell — no links in the raw HTML.

Discovery method: downloaded the page's JS bundle (`main-ED53DEV4.js`) and all 64 lazy-loaded chunks, then searched them for annual-report code. The component for this page calls:

```
GET https://api.bseindia.com/BseIndiaAPI/api/histannreport/w?scripcode=<code>
```

- `histannreport` comes from the site config (`url.histAnnReport = "/histannreport/w"`).
- The search box sends one company scrip code per request. There is **no list endpoint and no date filter**.
- Response shape: `{ "Table": [ { "Year": ..., "PDFDownload": ... }, ... ] }`
  - `Year` — fiscal year label (exact format not yet seen live).
  - `PDFDownload` — report link. Empty or `"---"` means no report for that year (seen in the page template code).
- The page collects all rows for the scrip, then slices 25 per view in the browser. So one request per company returns everything.

Ruled out: `/Data/XML/AnnualReportFeed.aspx` is only a latest-items RSS feed (currently empty channel). The investor-relations API (`InvAnnualReport/w`) is BSE's *own* annual reports, not listed companies.

## What is built

- `harvest_bse_annual` in `scripts/harvest_tier23.py` — same pattern as the working NSE-annual and India Ratings harvesters:
  - one request per scrip code, 2.5s ±10% jitter pacing, cookie seeding on `401`/`403`;
  - window guard on the `Year` value (most recent year in the label must be ≥ 2020, earliest ≤ 2026);
  - checkpoint file `data/index/f098-checkpoints/bse_annual.jsonl` (key `bse-annual-<scrip>`) — resumes without refetching done scrips;
  - rows are undated (only a year label exists) → they land as `needs_review / missing_date`, same as BSE Schemes of Arrangement.
- `load_scrip_map` — builds `symbol → (scrip code, ISIN, company)` from the universe CSV, optionally merged with a scrip-master CSV (`--bse-scrip-csv`).
- Parser support: `PDFDownload` added as a URL key in `parse_annual_report_row` (`src/nse_rag/tier23_harvest.py`); relative links are resolved against `https://www.bseindia.com`, `"---"` → no URL.
- Tests: `test_scrip_map_from_universe_csv`, `test_bse_annual_harvest_filtering_and_checkpoint` in `tests/test_tier23_harvest.py` — pass offline (full suite: 182 passed).

## Blocker 1 — API server returns 403 for this IP

- Live probe `GET .../histannreport/w?scripcode=500325` → **HTTP 403, Akamai "Access Denied"** page (416–418 bytes).
- The block is host-wide, not endpoint-specific: our known-good endpoint `AnnSubCategoryGetData/w` (used by `scripts/fetch_bse_filings.py`) returns the same 403.
- `www.bseindia.com` still works fine (200) — only the `api.` sub-domain refuses us.
- Likely cause: rate-triggered IP block from the discovery burst (54 chunk downloads + probes in a few minutes on 2026-12-28).
- Re-probed 2026-12-28 later the same day: **still 403**. We are not hammering it — single spaced retries only.
- Note: BSE QIP / Schemes harvests are unaffected (different host: `beta.bseindia.com`).

## Blocker 2 — no scrip-code list

The API needs numeric BSE scrip codes (e.g. Reliance = `500325`). We do not have a symbol→scrip mapping:

- `data/reference/equity_universe.csv` has a `bse_scrip` column, but it is **blank for all 2,635 rows** (`scripts/sync_universe.py` only fills it when a scrip-master CSV is supplied manually — none exists locally).
- The manifest's existing BSE rows (103 QIP/SoA) carry no scrip codes or ISINs.
- Tried the daily bhavcopy zip (`/download/BhavCopy/Equity/EQ241226_CSV.ZIP`): the `www` host returns the Angular shell HTML instead of a zip (HTTP 200, 16,612 bytes) — that download path no longer serves files directly.

Open options once the 403 clears:

1. BSE scrip-list / smart-search API (the page's company search must resolve name → scrip code somehow; that endpoint was not yet identified).
2. Test whether `scripcode=` accepts the NSE symbol string (e.g. `RELIANCE`) — unverified, needs one live request.
3. A scrip-master CSV obtained from BSE's equity reports section, fed via `--bse-scrip-csv`.

## Launch checklist (when both blockers clear)

1. Single live probe for one known scrip (e.g. `500325`) — confirm row shape: `Year` format and whether `PDFDownload` is a full URL or a path.
2. Adjust `_resolve_bse_pdf` if the live format differs; add a regression fixture from the real row.
3. Small live run (a few scrips, `--apply`) and reconcile DB rows vs returned rows.
4. Full run in tmux over the universe scrip map; progress = checkpoint lines / scrip count.
5. Reconcile: DB count vs checkpoint kept-sum; per-scrip row counts spot-checked against the website.
6. Update `eval/f09.8-source-coverage.md` row #6 and the journal (`docs/020-tier23-manifest.md`); re-run `scripts/audit_tier23.py`.

## Explicitly not claimed

- No BSE annual-report metadata has been harvested yet (0 rows).
- `PDFDownload` format, `Year` label format, and symbol-as-scripcode acceptance are **unverified** — the first live probe decides all three.
- Merge gate for F09.8 stays closed until this source (and the 3 running crawls) complete with audited coverage, or the scope is explicitly cut.
