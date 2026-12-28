# F09.8 / 020 — Tier 2 & Tier 3 Manifest Harvest: Requirements

Source of truth: `docs/feat/F09.8-T2-T3-manifest.md` (approved 2026-12-28, A001 yes).

- R001 Metadata only. No PDF downloads, no Gemma/PAIL, no embeddings, no EC2/Terraform.
- R002 Reuse `data/index/manifest.sqlite3` + F09.1 schema. Preserve Tier 1 and F001 rows exactly. No Tier 1 re-harvest, no F001 re-fetch.
- R003 Tier 2: credit rating rationales (CRISIL, ICRA, CARE, India Ratings) for listed issuers only; exclude unlisted entities and routine Issuer-Not-Cooperating micro boilerplate. Annual reports (NSE API, BSE fallback): ~1,000 companies, last 4-5 years, prefer consolidated; exclude standalone BRSRs, proxy forms, routine annexures initially.
- R004 Tier 3: SEBI orders/circulars; IPO offer docs (prefer RHP/final over DRHP, exclude micro-SME DRHP initially, keep DRHP if no RHP); BSE QIP, schemes of arrangement, buyback Letters of Offer. Keep supersession links.
- R005 Weekly windows where date filters exist, else paginated crawl. Resumable checkpoint JSONL per source/window. Never mark incomplete window complete. Report snapshot-only sources as snapshot-only.
- R006 Pacing 2.5s x uniform(0.9,1.1) per host, sequential, bounded retries/backoff, cookie refresh on 401/403 and periodically.
- R007 Bisect failing/capped windows (warn rows>=2000) down to 1 day; checkpoint sub-windows.
- R008 Unmapped -> doc_type unknown + unresolved reason, never a guessed type. Whitespace-normalized matching. Record raw title/category + URL kind (pdf/zip/html/unknown).
- R009 Fresh backup `manifest.sqlite3.bak-f098-pre-harvest` before writes; verify Tier 1/F001 counts unchanged after.
- R010 Long runs in tmux; checkpoint/DB state is progress proof, not stdout.
- R011 One small live probe per source before bulk harvest; inspect real output.
- R012 Audit `eval/f09.8-manifest-audit.md` + JSON: counts by tier/source/category/year, coverage, dedup, unresolved-by-reason, capped windows, checkpoint accounting, URL kinds.
- R013 Strict merge gate (spec s10): all sources exhausted + audit + tests + live probes before merge. Blocked source = merge blocker; scope cut needs operator approval.

- R014 Collection window (2026-12-28 decision, extended same day): 2020-01-01..2026-12-28 for all Tier 2/3 harvests. Pre-2020 rows are not inserted; drops counted (`dropped_pre_window`). Server-side date filters preferred. Undated rows kept unresolved. F001 preserved as-is (exception). Tier 1 remains 2022+ (merged, untouched).
