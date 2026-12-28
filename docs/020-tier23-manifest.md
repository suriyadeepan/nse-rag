# F09.8 / 020 — Journal

2026-12-28: A001 approved (live probes, manifest writes after backup, additive doc-type/schema only). Branch feat/f09.8-t2t3 from main a68e4d0. Spec docs/feat/F09.8-T2-T3-manifest.md updated with F09.5-F09.7 learnings.

2026-12-28 live probes (eval/f09.8-probe.json): BSE QIP (87 PDF links p1) and BSE SoA (16 PDFs) are server-rendered and harvestable now. CRISIL/ICRA/CARE/India Ratings, NSE annual page, SEBI orders/RHP/buyback return JS-shell HTML (200, no document links in raw HTML) — their data loads via per-portal JS APIs that need reverse-engineering per source. NSE annual API without seeded cookies returns 84-byte block page; curl seed got HTTP 403 (bot wall). SEBI master-circulars URL in spec 404s — correct path TBD from SEBI sitemap. ASP.NET postback pagination for BSE pages 2+ did not yield new rows in first attempt (page-1 only so far) — recorded, not hidden.

Bug found+fitted during BSE harvest: link text alone lacks dates; dates live in the table row. Extractor now captures row_text; _make falls back to parsing date from title. Regression tests added.

2026-12-28 SEBI enforcement orders — API DISCOVERED + harvesting:
- Listing pages are server-rendered; pagination is POST /sebiweb/ajax/home/getnewslistinfo.jsp (found in /js/entry.js searchFormNewsList), params sid=2 ssid=9 smid=<category> doDirect=<0-based page>, 25 rows/page, hidden totalpage. Python requests needed Referer/Origin/Content-Type headers or SEBI returns HTTP 530 BLOCKED (curl worked without; fixed in adapter).
- Categories (smid: label: live count): 1 Orders of SAT 2447; 2 Chairperson/Members 6443; 3 Settlement (Board) 1994; 146 Settlement (Tribunal/Court) 27; 4 RTI Act AA 6424; 5 Corporatisation/Demutualisation 20; 6 AO 12031; 7 Courts 1118; 77 Special Courts 102; 133 ED/CGM 452; 138 Reg 30A Intermediaries 53. TOTAL ~31,094 — spec "~4K" estimate was wrong; real portal count governs.
- Detail URL pattern enforcement/orders/<mon-yyyy>/<slug>_<id>.html; stable id = numeric suffix -> doc_id sebi-order:<id>. Detail page embeds PDF via iframe /web/?file=/sebi_data/attachdocs/<ts>.pdf — resolved at download stage, NOT fetched in F09.8 (metadata only).
- Parser bug fixed live: some anchor texts contain <br/> + nested PDF <a> (23/25 parsed -> 25/25 after fix). Regression test added.
- Live probe: smid=6 pages 1-2 = 50 rows inserted, 0 missing dates. Fresh backup manifest.sqlite3.bak-f098-pre-sebi-orders (1.65GB) verified.
- Full bulk launched in tmux f098sebi-full, checkpoint data/index/f098-checkpoints/sebi_orders.jsonl (resumable). Estimated ~85 min at 2.5s pacing. Strict gate: source counts as covered only when checkpoint pages == totalpage per category and DB count reconciles with portal total.

2026-12-28 WINDOW DECISION: user cut collection to 2022+ (Tier 1 parity; research window starts 2022). Unbounded SEBI run stopped at checkpoint page 116 (smid1 SAT complete = 2447 rows all <=2015, smid2 p0-15 = 400 rows >=2023, AO probe 50 rows). Actions: (1) DELETE 2447 pre-2022 SEBI rows (backup bak-f098-pre-sebi-orders predates bulk); (2) adapter gained date_from filter counted as dropped_pre_window; (3) RESUME from same checkpoint — completed pages not re-fetched. Spec s3 + R014 + P008/P009 updated.
