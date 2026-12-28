# F09.8 / 020 — Journal

2026-12-28: A001 approved (live probes, manifest writes after backup, additive doc-type/schema only). Branch feat/f09.8-t2t3 from main a68e4d0. Spec docs/feat/F09.8-T2-T3-manifest.md updated with F09.5-F09.7 learnings.

2026-12-28 live probes (eval/f09.8-probe.json): BSE QIP (87 PDF links p1) and BSE SoA (16 PDFs) are server-rendered and harvestable now. CRISIL/ICRA/CARE/India Ratings, NSE annual page, SEBI orders/RHP/buyback return JS-shell HTML (200, no document links in raw HTML) — their data loads via per-portal JS APIs that need reverse-engineering per source. NSE annual API without seeded cookies returns 84-byte block page; curl seed got HTTP 403 (bot wall). SEBI master-circulars URL in spec 404s — correct path TBD from SEBI sitemap. ASP.NET postback pagination for BSE pages 2+ did not yield new rows in first attempt (page-1 only so far) — recorded, not hidden.

Bug found+fitted during BSE harvest: link text alone lacks dates; dates live in the table row. Extractor now captures row_text; _make falls back to parsing date from title. Regression tests added.
