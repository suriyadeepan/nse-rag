# F09.4 — LLM-Based Reg 30 Materiality Classification: Requirements

Source spec: `docs/feat/F09.4-reg30-filter.md` (Proposed). Depends on F09.3
(merged, PR #13). Branch: `feat/reg30-filter`. No UI. No Alembic (SQLite
manifest, F09.1).

## R001 Objective
Add a local-only LLM materiality step between F09.3 deterministic triage
(`queued_download`) and selective download, for `reg30_event` records only.
Non-Reg-30 Tier 1 types keep exact F09.3 behaviour.

## R002 Inputs (metadata only, never fetch a PDF to classify)
From the manifest row + `raw_meta_json` already stored: title (`desc`),
category (`attchmntText`), `voiceSummary` when present, symbol/company,
filing date. Insufficient evidence -> REVIEW without a model call.

## R003 Output (strict, validated)
`{decision: KEEP|DROP|REVIEW, category: <closed enum>, materiality: HIGH|MEDIUM|LOW, reason: short evidence-based str, confidence: 0..1}`.
Invalid/malformed/timeout/model-unavailable output -> REVIEW (fail closed,
never DROP, never guess KEEP).

## R004 Dispositions
- KEEP -> `queued_download` (existing flow unchanged)
- DROP -> excluded from download, record + auditable reason retained
- REVIEW -> parked, visible, operator-dispositionable; never silently discarded
- Never rewrite `downloaded`/`indexed` rows; never remove Qdrant points.

## R005 Audit persistence
Every classification persisted in the manifest: decision, category,
materiality, reason, confidence, model name/version, evidence provenance
(input field set + SHA-256 of the prompt input), timestamp. Append-only
history (re-classification adds a row, never overwrites).

## R006 Runtime
Local inference only, no cloud LLM API, no new native dependency (httpx is
already a direct dependency). Disabled by default: with the classifier off,
pipeline behaviour is byte-identical to merged F09.3.

## R007 Evaluation (before any production default-on)
Labelled dataset exported from manifest metadata (no PDF downloads);
benchmark >=2 local candidate models on identical inputs; report KEEP
precision/recall, material false-negative rate, DROP accuracy, REVIEW rate,
latency, memory. Priority: minimise false negatives over rejection rate.
The spec's 75-85% rejection / 70-85% drop figures are hypotheses, not targets.

## R008 Non-goals
No new document categories; no changes to transcripts/presentations/results
filtering; no bulk backfill; no manifest/architecture replacement; no
Chroma/Qdrant, embedding, chunking, or retrieval changes; no cloud APIs.

## Operator decisions (2026-12-28, autopilot group approval)
- **A016.1 REVIEW representation:** new `IngestStatus.NEEDS_REVIEW`
  (`needs_review`); downloader skips it; operator CLI promotes to
  `queued_download` or drops to `skipped_noise` with reason.
- **A016.2 Labelled dataset:** stratified ~300 from the 521 queued smoke
  rows (option a), labelled by the **agent**, not the operator — explicit
  operator override of spec section 7's human-labelled requirement. Labels
  are agent-authored from the section 4 rubric, blind to classifier output;
  ambiguous -> REVIEW. Eval metrics are therefore agreement-with-agent-labels,
  NOT independent human gold; this caveat must appear in every eval report.
- **A016.3 Runtime/model:** local **PAIL server** (RTX 3060 Ti 8GB) via its
  MCP `llm_infer` tool, following
  `~/repo/pail/docs/tutorial-llm-document-classification.md` (Step 4 client
  pattern). Selected model: `gemma-4-e4b-it-ud-q4_k_xl` (exact id confirmed
  via `model_list` at runtime). No model downloads. Comparator in eval: any
  other already-present <=9B PAIL model, if listed; otherwise single-model
  eval with the caveat recorded.
