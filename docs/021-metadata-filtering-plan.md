# F10.1 Plan — Three-Tier Metadata Filtering

Branch: `feat/f10.1-metadata-filtering` from `main`.

## Steps
1. Docs 021 (requirements/plan/todo/journal) + `.current` (local).
2. New module `src/nse_rag/metadata_filter.py`:
   - Pure deterministic `decide()` per tier -> KEEP / DROP / REVIEW / IDENTITY_REVIEW / GEMMA, always with `filter_reason`.
   - Company name match with Limited/Ltd/Pvt variants stripped (Tier 2 issuer from title prefix or company_name).
   - Tier 3 supersession grouping (draft vs final, same issuer).
   - URL checks: missing -> REVIEW, `.zip` -> DROP, unknown host -> REVIEW.
3. Tier-aware Gemma prompt in `reg30_classifier.py` (Tier 1 Reg 30 prompt unchanged; Tier 2/3 prompts added). Fail closed.
4. Runner `scripts/filter_week_f101.py`:
   - Dry-run by default. `--apply` requires backup file `manifest.sqlite3.bak-f101-pre-triage` next to a real manifest.
   - Order: PAIL preflight (model_list + smoke) -> deterministic -> Gemma (ambiguous only, checkpointed in DB) -> audit.
   - Eligible only: Tier 1 `queued_download`; Tier 2 `discovered`/`needs_review`; Tier 3 `discovered`. In date range only.
5. Tests: `tests/test_metadata_filter_f101.py` (offline). Full suite must pass.
6. Live run: copy-proof first, backup, then real run under caffeinate if >20 min. Audit `eval/f10.1-week-audit.md` + `.json`.
7. Merge only after live smoke works (F09.7 gate).

## Decisions
- A001 end date = today. A002 identity-REVIEW, then Gemma for still-unmatched rows (user rule 2026-12-29, overrides earlier 'no Gemma for names'). A003 old DROP untouched. A004 supersession counts once.
