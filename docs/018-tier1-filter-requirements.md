# F09.6 Requirements — Tier 1 Deterministic Noise Reduction

Source spec: `docs/feat/F09.6-T1-deterministic-filter.md`. F09.5 merged (PR #15).

## Goal
Cut 449,251 queued docs to a defensible ~90,000 candidate corpus with deterministic rules only. No LLM, no PDFs, no embeddings.

## Decisions (user approved 2026-12-28, all recommended)
- A018.1: Add `DocType.UNKNOWN`. Unmapped filings get `unknown`, never a fake `reg30_event`. Triage decides by materiality keyword.
- A018.2: Hard-drop now only confirmed safe rules: `loss of share certificate(s)`, `newspaper advertisement(s)`. Other big buckets (Generic Updates 44,253; Outcome of Board Meeting 23,849; Press Release 21,080; SEBI Depositories Certificate 20,244; Shareholders Meeting 19,376; Takeover Regulation 11,012) are sample-checked first; no blind drops.
- A018.3: Status reset on the real manifest needs a dry-run report + explicit operator approval before applying. Backup first. Exclude `exchange_circular`, `downloaded`, `indexed`. Never touch F001 rows or F09.4 classification history.
- A018.4: ~90,000 doc target is a guide, not a quota. Hard cap 1M projected chunks (at 10.1/doc). Never drop a real material filing to hit a number; report excess + selection plan for F09.7 instead.

## Acceptance
- Both defects fixed (needle wording, unmapped default bypass) with regression tests.
- Non-Reg30 types audited separately (URL quality, dup, counts by year).
- Audit groups Reg 30 noise by `title` (NSE `desc`), not polluted `category`.
- Re-triage reproducible + auditable; before/after counts in `eval/f09.6-manifest-audit.md` + JSON.
- Full suite green. Zero PDFs, zero LLM calls, zero Qdrant writes.

## 2026-12-28 revision (user direction)
Scope revised with the spec in `docs/feat/F09.6-T1-deterministic-filter.md`: F09.6 builds and proves the deterministic + Gemma filtering mechanism offline. No bulk downloads, no bulk classification, no real-manifest reset in F09.6. The 100-real-PDF pilot is F09.7. F09.6 only.
