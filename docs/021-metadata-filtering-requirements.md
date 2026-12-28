# F10.1 Requirements — Three-Tier Metadata Filtering

Source spec: `docs/feat/F10.1-metadata-filtering-3-tier.md` (local).
Date range: 2026-12-21 through run day ("today"), inclusive. Never a fixed past end date.

## Goal
Pick good documents from the manifest by metadata only, for all 3 tiers.
No PDF download. Output a clean, auditable KEEP set for F10.2.

## Rules (approved A001-A004, 2026-12-29)
- A001: End date = today at run time.
- A002 (updated 2026-12-29 by user): Tier 2 unmatched issuer = identity-REVIEW first (fix name match Limited/Ltd in code), **then also sent to Gemma**. Never DROP for unmatched name alone. Keep `identity_unresolved` in the reason for audit separation.
- A003: Old DROP rows stay DROP. Re-judge only eligible rows in range.
- A004: Tier 3 draft->final paper chain counts once. Final wins, draft linked as superseded.

## Built-in lessons (from F09 journals)
- Never default unmapped rows to Reg 30.
- Noise needles must match real titles, whitespace-normalized.
- Generic titles (Updates, General Updates, Press Release, Outcome of Board Meeting) are ambiguous -> Gemma, else REVIEW.
- Audit noise by clean title, not polluted category.
- Copy-proof + backup before any real write.
- Undated rows (Tier 2: 11,764; Tier 3: 261) are counted and held out. Never guess dates.
- CARE is latest-only (17,032 rows). Never claim full CARE history.
- Report projected chunks vs ~1M cap.

## Gemma rule
- Always via PAIL local server, model `gemma-4-e4b-it-ud-q4_k_xl`.
- Only ambiguous rows go to PAIL.
- Any failure or weak output -> REVIEW (safe stop). Never auto KEEP/DROP.
- Any PAIL bug -> append to `~/repo/pail/docs/pail-bugs.md`.

## Safety
- Preserve F001 (7,548 indexed). Counts must not decrease.
- Preserve classification history (append-only).
- REVIEW rows never enter F10.2 download.
