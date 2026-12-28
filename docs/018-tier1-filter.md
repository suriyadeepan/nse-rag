# F09.6 Journal — Tier 1 Deterministic Noise Reduction

## 2026-12-28 — Plan approved, F09.5 merged
- F09.5 merged via PR #15 (merge commit 7020506). T005 of F09.5 closed by the merge.
- User approved all three recommendations: merge F09.5 first; add `DocType.UNKNOWN` (A018.1); hard-drop only loss-of-share-certificates + newspaper ads now, sample-check other buckets first (A018.2).
- Reset of real manifest statuses stays approval-gated after dry-run (A018.3). ~90K target is a guide; 1M chunks hard (A018.4).

## 2026-12-28 — T001–T004 done; T005 evidence (backup + simulation + dry-run)
- T001: `DocType.UNKNOWN` added; NSE/BSE/RSS parsers no longer default unmapped filings to Reg 30; triage rule 5 bypass (stored Tier 1 type queued free) removed — unmapped + no materiality keyword → `skipped_noise/non_material_update`, doc_type `unknown`. Tests: unmapped parse, stored-reg30 bypass regression.
- T002: needles `loss of share certificate(s)`, `newspaper advertisement(s)` added; `_matches` whitespace-normalizes both sides. Tests use real title shapes incl. double-space.
- T003: audit groups Reg 30 noise by normalized `title` (not `category`); per-type URL validity; chunk cap 2M → 1M (F09.6 hard budget).
- T004: `IS_TESTING=1 uv run pytest -q` → 144 passed. Ruff clean on new files; pre-existing findings in legacy files untouched.
- Bucket sample-check (live manifest, read-only): `Updates` 44,253 (11% materiality-hit in category+title), `General Updates` 31,470 (10%), `Press Release` 21,080 (12%), `Shareholders meeting` 19,376 (0.4%), SEBI Depositories Certificate 20,244 (0% — drops via rule 5, no new needle needed), `Outcome of Board Meeting` 23,849 (4% hit but stays queued: mapped Tier 1 by category needle; content is in the PDF — unresolved for F09.7), Takeover disclosures 11,012 (86% hit on "acquisition" — unresolved for F09.7). Non-Reg30: investor_presentation top title "Analysts/Institutional Investor Meet/Con. Call Updates" 49,276 (mostly schedule-of-meet notices by category sample) and transcript same title 11,930 — mapping pollution flagged for F09.7, not changed here (A018.2 sample-first rule).
- Exact simulation of new triage over all 778,979 queued+noise Tier 1 rows (read-only, no writes): queued 449,251 → **210,621** (reg30 92,633; financial_result 39,177; investor_presentation 64,946; transcript 13,865). Top new drop reasons: outside_universe 212,324 (unchanged), non_material_update 192,925, newspaper publication 42,688, loss of share certificate 40,487. Projected chunks ≈2.13M > 1M cap → selection plan needed in F09.7 (A018.4: no forced drops).
- Backup: `data/index/manifest.sqlite3.bak-f096` (1.5GB copy). Dry-run tool `scripts/retriage_manifest.py` (default dry-run, tests green): eligible = queued+noise Tier 1 only.
- GATE: real reset + re-triage waits for operator approval of the dry-run counts.

## 2026-12-28 — Scope revised; T006 mechanism proof on a copy
- User revised F09.6: build/prove the deterministic + Gemma mechanism in F09.6; 100-real-PDF pilot in F09.7. Spec rewritten (`docs/feat/F09.6-T1-deterministic-filter.md`, local/gitignored). Real-manifest reset deferred to F09.7 prep (still approval-gated). F09.6 only — no F09.7 start.
- Gemma ambiguous-only selection: `is_ambiguous_reg30` (generic-title bucket or no explicit doc_type mapping) + `run_classification(ambiguous_only=..., triage_config=...)` + CLI `--ambiguous-only`. Hard-kept mapped rows are skipped (`skipped_hard_keep`), never sent to PAIL. Optional `stats` collects latency total/max + error count; count keys unchanged (F09.4 tests green).
- Download readiness: `scripts/download_queued.py` already downloads `queued_download` only, validates official host, PDF magic, size bounds, SHA-256 + duplicate detection, distinct states. Added test: `needs_review` rows are outside the downloader's eligible set.
- Copy proof: manifest copied to `/tmp/f096-copy.sqlite3`; `retriage --apply` reset 778,979 rows on the copy; offline triage → queued 210,621 / skipped_noise 568,358 — exactly the read-only simulation. Audit written to `eval/f09.6-manifest-audit.md` (+ JSON). Verified: real manifest untouched (449,251 queued), F001 rows identical copy vs real (7,548 indexed / 23 downloaded / 43 dup), classifications 0 = 0 untouched.
- Remaining noise queued on the copy is headed by Updates (14,400), Takeover disclosures (9,466), Outcome of Board Meeting (8,792), General Updates (7,038) — these are the ambiguous Reg 30 pool for Gemma in the F09.7 pilot, plus non-Reg30 mapping pollution (investor-presentation "Con. Call Updates" 49,276) flagged for F09.7.
