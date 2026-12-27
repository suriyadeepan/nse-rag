# F09.4 — Reg 30 Classifier: TODO

Lineage: R001-R008 -> P001-P006 -> T001-T008. Branch `feat/reg30-filter`.

- [x] T001 Schema/status (R004,R005 -> P003.1,P003.2)
  - `IngestStatus.NEEDS_REVIEW`; append-only `classifications` table in
    SCHEMA_SQL; `Manifest.record_classification`, `classifications_for`,
    `mark_needs_review` helpers. Non-reg30/indexed rows untouched.
- [x] T002 Classifier core (R002,R003,R006 -> P003.1)
  - `src/nse_rag/reg30_classifier.py`: metadata prompt builder (title,
    category, voiceSummary truncated, symbol/company/date; thin evidence ->
    REVIEW without call), closed category enum, pydantic output validation,
    confidence threshold (default 0.60) -> REVIEW, protocol seam + stub.
  - Acceptance: bad JSON/enum/confidence, transport failure, low confidence
    all -> REVIEW with category `uncertain`; never DROP on failure.
- [x] T003 PAIL client (R006 -> P003.1, A016.3)
  - `PailReg30Classifier` via httpx to MCP `llm_infer` (tutorial Step 4):
    thinking=off, temperature=0, structured-content unwrap only, retry-once,
    env config (`REG30_PAIL_*`, `PAIL_API_KEY[_FILE]`), key never logged.
  - Acceptance: unit tests with mocked httpx transport (CI: no network);
    live smoke separate (T007).
- [x] T004 Pipeline step + disposition CLI (R001,R004 -> P003.3)
  - Classify only `reg30_event`+`queued_download`; KEEP stays queued
    (`reg30_keep:<cat>`), DROP -> `skipped_noise` (`reg30_drop:<cat>`),
    REVIEW -> `needs_review` (`reg30_review:<cat>`); audit row per doc.
  - CLI: `python -m nse_rag.reg30_classifier --manifest [--limit] [--force]`,
    `--disposition review|drop --doc-id ...` for operator review handling.
  - Idempotent/resumable: skip docs already classified for same model+input hash.
- [x] T005 Tests (R003-R006 -> P004)
  - `tests/test_reg30_classifier.py`: prompt/validation/threshold/failure
    paths, manifest audit append-only, status transitions, non-reg30 and
    indexed untouched, idempotent re-run, end-to-end stub triage->classify->
    download_queued selects only KEEP.
- [x] T006 Eval sample + agent labels (R007 -> P003.4, A016.2)
  - `scripts/export_reg30_eval_sample.py`: stratified ~300 from smoke
    manifest -> `data/eval/reg30_sample.jsonl` (recommended label left blank).
  - Agent labelling pass (blind, spec s4 rubric): fill `label`+`label_note`;
    ambiguous/insufficient -> REVIEW. Record method in journal.
- [x] T007 Eval run + live smoke (R007 -> P003.5)
  - `scripts/evaluate_reg30_classifier.py` (+report JSON): PAIL gemma primary,
    already-present <=9B comparator if `model_list` offers one; KEEP P/R,
    FN rate, DROP accuracy, REVIEW rate, latency (per-call timings), memory.
  - Live smoke on a COPY of smoke manifest (/tmp), never the live manifest;
    verify exact model id via `model_list` first.
- [x] T008 Gates + docs close-out (R008 -> P004,P006)
  - `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`;
    journal evidence; TODO statuses; commit+push per AGENTS.md.
  - Out of scope confirmed: no default-on enablement (follow-up approval),
    no backfill, no backend/retrieval changes.
