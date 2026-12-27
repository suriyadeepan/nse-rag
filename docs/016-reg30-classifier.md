# F09.4 — Reg 30 Classifier: Journal

## 2026-12-27 — Autopilot preflight + plan
- Branch `feat/reg30-filter` cut from `main` @ bdeee18 (F09.3 PR #13 merged).
- Baseline: `uv run pytest -q` -> 102 passed. Tracked tree clean; untracked
  pre-existing `data/pdfs/` (2.0GB) untouched; `docs/user/` not read (AGENTS.md).
- Facts: smoke manifest `/tmp/f093-smoke.sqlite3` holds 521 queued reg30 rows
  with desc/attchmntText/voiceSummary in raw_meta_json; live manifest has none.
  Machine Apple M1 16GB (no 8GB-VRAM GPU); Ollama installed, qwen3:4b pulled.
- No Alembic in this repo: manifest is SQLite with idempotent DDL.
- Plan + requirements written (016-*); awaiting group approval. No code yet.

## 2026-12-28 — Group approval (autopilot gate)
- A016.1 = `needs_review` status (recommended option a). Approved.
- A016.2 = stratified ~300 from smoke 521 (option a), but **agent labels** —
  operator override of spec s7 human labelling. Caveat recorded in
  requirements/plan: metrics are agreement with agent labels, not human gold.
- A016.3 = PAIL server, `gemma-4-e4b-it-ud-q4_k_xl`, per
  `~/repo/pail/docs/tutorial-llm-document-classification.md`. Ollama plan
  superseded; no downloads. PAIL `/health` HTTP 200 at preflight.
- Plan revised in place (P002/P003); proceeding to tasks/implement/converge.
ANALYZE: lineage R001-R008->P001-P006->T001-T008 complete; overlaps: P003.4/P003.5 in T006/T007; no orphan tasks. One caveat (already recorded): A016.2 agent labels vs spec s7 human labels = operator override, not a defect to fix silently.

## 2026-12-28 — Implementation T001-T006 (eval running)
- `IngestStatus.NEEDS_REVIEW` added; append-only `classifications` table +
  Manifest helpers. `tests/test_schema.py` enum count 8->9.
- `src/nse_rag/reg30_classifier.py`: metadata prompt (title/category/desc/
  voiceSummary), closed category enum, strict pydantic output, confidence
  threshold 0.60 -> REVIEW, thin-evidence -> REVIEW without model call,
  `PailReg30Classifier` (MCP llm_infer, thinking=off, temp 0, structured
  unwrap only, retry-once, env/key-file config, key never logged), stub for tests.
- Pipeline `run_classification` + operator `apply_disposition` CLI.
- Smoke bug found+fixed: prompt initially omitted voiceSummary (generic
  titles invisible to model) -> included; JSON fences/prose extraction added
  (schema still strict). Smoke 5: KEEP recall 3/3 after fix, over-KEEPs DROPs.
- `model_list` verified: `gemma-4-e4b-it-ud-q4_k_xl` fits_vram=true 3.8GB;
  comparator present: `granite-4.1-8b-ud-q4_k_xl` 6.6GB fits.
- Eval sample: stratified 300/521 queued smoke rows; agent blind labels:
  KEEP 91 / DROP 129 / REVIEW 80 (`data/eval/reg30_sample.jsonl`, A016.2 caveat).
- Ruff: baseline repo has 97 pre-existing errors (untouched files fail too);
  formatted/check-fixed new files only.
- Unit: 20 new reg30 tests pass; full suite 120 passed pre-eval-script tests.
- Eval run via tmux (nohup from exec shell died silently - tutorial lesson 9).

## 2026-12-28 — Eval v1: gemma-4-e4b (300 rows, PAIL)
- Report: `data/eval/reg30_report_gemma.json`. Agreement with agent labels:
  KEEP precision 0.382, KEEP recall 0.868, KEEP dropped (dangerous FN) 13.2%,
  DROP accuracy 0.504, REVIEW rate 0.003, latency median 1.37s p95 1.73s.
- Diagnosis: model over-KEEPs (207/300 predicted KEEP), almost never REVIEWs,
  confidence uninformative (correct/wrong both ~0.9-1.0). Errors concentrate
  in: any resignation -> leadership_exit, routine tax orders -> enforcement,
  rumour denials -> enforcement, reaffirmed ratings -> credit_rating_action.
- Prompt v2 applied (narrow KEEP definitions, explicit DROP list, REVIEW for
  generic/no-amount text). Granite v1 comparator running for baseline.
- Caveat: my labelling view truncated voiceSummary/category display, so some
  REVIEW labels had less evidence than the classifier prompt (full text).
- Granite comparator aborted at ~20 min (>> gemma's 6.9 min for 300 rows;
  no partial results are written by the eval script). Gemma-only eval stands
  per A016.3 (operator-selected pareto model); recorded as a caveat, not hidden.
- Bug filed+fixed: `docs/016-reg30-granite-eval-bug.md` (eval buffered all
  results in memory; aborted granite run lost ~20 min). Eval now streams
  per-row JSONL; regression test added.

## 2026-12-28 — Eval results + live smoke + converge
- gemma v1: P 0.382 / R 0.868 / FN-drop 13.2% / DROP-acc 0.504 / REVIEW 0.3%.
- gemma v2 (prompt tightening): P 0.559 / R 0.879 / FN-drop 7.7% /
  DROP-acc 0.767 / REVIEW 10.3% / accuracy 67.3% overall, 81.4% on
  KEEP/DROP-labelled rows; latency median 1.25s. v1->v2 flips: +67/-10.
  Reports: `data/eval/reg30_report_gemma*.json`; failure analysis:
  `data/eval/reg30_failure_analysis.md` (REVIEW-boundary and tax-order
  materiality dominate errors; confidence uninformative).
- Granite comparator aborted ~20 min (buffering bug filed in
  `docs/016-reg30-granite-eval-bug.md`, fixed with streaming writes).
- Live smoke PASS on a COPY of the smoke manifest (--limit 20): 20 audit
  rows, 13 DROP->skipped_noise, 6 KEEP stayed queued, 1 REVIEW->needs_review;
  original manifest never written by the classifier.
- CONVERGED with caveats: agent labels (A016.2), single-model eval
  (A016.3 selection + granite abort), production default-on NOT enabled
  (separate follow-up approval per plan P006).
