# F09.6 Plan — Tier 1 Deterministic Noise Reduction

Requirements: `docs/018-tier1-filter-requirements.md`. Branch `feat/f09.6-tier1-filter` from merged main.

## Facts (checked in code)
- `schema.py`: `DocType` closed enum, `doc_type` required non-null → A018.1 adds `UNKNOWN` (additive, no migration; SQLite stores text).
- `scripts/fetch_nse_filings.py:62,107`: `parse_nse_announcement`/`parse_rss_item` default unmapped → `REG30_EVENT`.
- `triage.py:106-112`: rule 5 queues any row whose stored `doc_type` is Tier 1 — this is the bypass for defaulted rows (parser and triage share `map_doc_type`, so a stored Tier 1 type with no keyword match only comes from the default).
- `config/tier1_filters.json`: has `lost share certificate`, `newspaper publication`; titles say "Loss of Share Certificate(s)", "Newspaper Advertisements".
- `scripts/audit_manifest.py:52`: groups Reg 30 noise by `category`; cap hardcoded 2,000,000 → F09.6 hard cap is 1,000,000.

## Tasks
- T001 Fix default: add `DocType.UNKNOWN`; parsers use it for unmapped; triage rule 5 loses the stored-Tier-1 bypass — unmapped + materiality keyword → queued Reg 30, else `skipped_noise/non_material_update` with doc_type `unknown`. Tests: unmapped parse, RSS parse, triage bypass regression, legacy stored-reg30 row still dropped without materiality.
- T002 Fix needles: add `loss of share certificate`, `loss of share certificates`, `newspaper advertisement(s)`; whitespace-normalize haystack in `_matches` (casefold + collapse spaces, both sides). Tests with real title shapes; ensure a material title containing e.g. "order" is not dropped by new rules.
- T003 Audit upgrade: group Reg 30 noise by normalized `title`; add per-type URL-validity + duplicate stats; chunk cap 1,000,000; report title distinct from category. Tests updated.
- T004 `IS_TESTING=1 uv run pytest -q`; ruff on touched files.
- T005 Sample-check big buckets from the live manifest (read-only): counts + example titles per bucket; report which (if any) extra hard-drop is safe. Backup manifest (`cp` to `manifest.sqlite3.bak-f096`). Dry-run reset report: eligible rows by prior status × doc_type. **GATE: operator approval.**
- T006 (after approval) Controlled reset script (`scripts/retriage_manifest.py`, dry-run default, `--apply`): eligible Tier 1 `queued_download`/`skipped_noise` → `discovered`, `filter_reason` cleared; excludes circulars/downloaded/indexed; classifications untouched. Re-run triage offline; write `eval/f09.6-manifest-audit.md` + JSON counts; before/after tables; matched examples for new rules.
- T007 Journal results; commit per task; PR to main.

## Risks
- Recount may stay above ~99K docs (1M chunk cap ÷ 10.1). Then: documented selection plan for F09.7, no forced drops (A018.4).
- Stored `reg30_event` on legacy rows: triage re-derives type; rule-5 bypass removed so defaults no longer pass.
- Survivorship bias unchanged (today's 2,635-company universe); reported, not fixed here.
