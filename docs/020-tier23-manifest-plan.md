# F09.8 / 020 — Plan

Branch: `feat/f09.8-t2t3` (from main f370096 lineage, current main a68e4d0).

- P001 Schema (additive): `tier`, `url_kind` columns on documents (nullable ALTER), fields on DocumentMetadata. No new doc_types needed: rating=CREDIT_RATING, annual=ANNUAL_REPORT/BRSR, SEBI order/circular exist, IPO=IPO_OFFER_DOC, QIP/SoA/buyback=SPECIAL_SITUATION with category preserved. Existing rows untouched (NULL tier).
- P002 `src/nse_rag/tier23_harvest.py`: pacing+jitter, url_kind, whitespace norm, checkpoint JSONL load/append, generic window runner with bisection + cookie-refresh callback, HTML link extraction (stdlib), parsers per source family returning (record, disposition), universe/ISIN + noise filtering with reasons.
- P003 `scripts/harvest_tier23.py`: CLI `--probe-only` (1 page/week per source, no writes), `--dry-run`, `--apply` (backup check + writes), `--source`, date range, checkpoint dir `data/index/f098-checkpoints/`.
- P004 `scripts/audit_tier23.py`: counts + audit md/json, Tier1/F001 preservation check vs backup.
- P005 Tests `tests/test_tier23_harvest.py`: bisect, cookie refresh mock, checkpoint resume, url_kind, unknown/unlisted/INC/BRSR/proxy filtering, parsers per family, idempotent re-run, preservation.
- P006 Live probe each source, record `eval/f09.8-probe.json`; adapt parsers to real shapes; bulk harvest in tmux per checkpoint; final audit; merge only if gate s10 met, else report blockers + ask scope decision.

Compatibility: pure stdlib + existing httpx/requests; SQLite additive columns backward compatible. VERIFIED: fetch_nse_filings already proves pacing/bisect/checkpoint pattern at 840K rows.

- P008 Date-window enforcement: SEBI adapter filters filing_date < 2022-01-01 at insert (`date_from`), counted per page in checkpoint. Resume: existing `sebi_orders.jsonl` checkpoint honoured — completed pages are never re-fetched (116 pages at cut decision). Pre-2022 rows already inserted (2,447 SAT) trimmed by DELETE on source_system='sebi' AND filing_date<'2022-01-01' (backup bak-f098-pre-sebi-orders taken before bulk).
- P009 SEBI orders API (discovered live): POST getnewslistinfo.jsp sid=2 ssid=9 smid=1,2,3,146,4,5,6,7,77,133,138; 25/page; Referer/Origin headers required (else HTTP 530). Next: same API sid=3 for RHP (ssid=15 smid=12/78), buyback (ssid=22 smid=18), master circulars (sid=2 category TBD).
