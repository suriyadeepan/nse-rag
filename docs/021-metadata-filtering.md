# F10.1 Journal — Three-Tier Metadata Filtering

## 2026-12-29 — Start
- Spec: `docs/feat/F10.1-metadata-filtering-3-tier.md`. Range 2026-12-21..today.
- Baseline (live query): manifest 1,022,435 rows. Week: Tier 1 blank-tier 2,706 (502 queued), Tier 2 769 (493 needs_review), Tier 3 24 discovered. Max filing_date 2026-12-28. F001 indexed 7,548.
- Approved: A001 today end date; A002 Tier 2 identity-REVIEW (no Gemma for names); A003 old DROP untouched; A004 Tier 3 chain counts once.
- Tier 2 note: issuer name sits in title prefix (e.g. "Popular Wheelers India Private Limited:Rating migrated..."), company_name is often null. Match must use title prefix + company_name.
