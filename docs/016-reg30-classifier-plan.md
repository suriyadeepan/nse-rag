# F09.4 — Reg 30 Classifier: Plan

Requirements: `docs/016-reg30-classifier-requirements.md`. Status: awaiting
group approval (autopilot gate). No code changes before approval.

## P001 Evidence base (preflight, 2026-12-27)
- `main` @ bdeee18 (F09.3 merged PR #13); tracked tree clean; baseline
  `uv run pytest -q` = 102 passed. Untracked pre-existing `data/pdfs/`
  (2.0GB) left untouched/unstaged; `docs/user/` ignored per AGENTS.md.
- Smoke manifest `/tmp/f093-smoke.sqlite3`: 521 `reg30_event` rows in
  `queued_download` (778 already `skipped_noise`, 27 indexed - untouchable).
  `raw_meta_json` carries `desc`, `attchmntText`, and a rich `voiceSummary`
  paragraph - sufficient metadata-only evidence for most NSE rows.
- Live `data/index/manifest.sqlite3` has zero reg30 rows (F09.3 smoke used
  the /tmp manifest); eval export must accept an explicit `--manifest`.
- Machine: Apple M1, 16GB unified memory, no discrete/8GB-VRAM GPU.
  Ollama + llama.cpp installed; `qwen3:4b` (2.5GB) already pulled; Ollama
  server not currently running.

## P002 Architecture compatibility
| Item | Class | Evidence |
|---|---|---|
| Python 3.13 / uv | VERIFIED | baseline tests pass |
| httpx direct dep | VERIFIED | pyproject (`httpx>=0.28,<1`) |
| SQLite manifest extension | VERIFIED | stdlib sqlite3; idempotent DDL pattern in `Manifest.__init__` |
| Ollama on Apple Silicon arm64 | SUPERSEDED | A016.3 selects PAIL instead (no local downloads) |
| PAIL server (RTX 3060 Ti 8GB, llama-swap GGUF) | VERIFIED | `GET /health` 200 on 2026-12-28; tutorial Step 4 MCP client pattern; gemma-4 E4B Q4 fits 8GB |
| 8GB VRAM GPU profile (spec candidate) | UNKNOWN | no discrete GPU here; measure on M1 unified memory, report honestly |
| BSE live coverage | UNKNOWN | F09.3 smoke got HTTP 403; fixtures pass. Classifier must not claim BSE coverage |

## P003 Design
1. `src/nse_rag/reg30_classifier.py` (new):
   - `Reg30Classifier` protocol seam + `PailReg30Classifier`: httpx POST to
     PAIL MCP `/mcp` `tools/call` `llm_infer` (tutorial Step 4 pattern).
     `thinking="off"` (Gemma defaults to thinking-on; empty content +
     reasoning_content = failure -> REVIEW), `temperature=0.0`,
     `max_tokens>=512`; parse ONLY the structured `content` field of the
     F02.1+ unwrap, never bare-parse the raw blob; retry once after 3s on
     transport errors (tutorial: ~5% dropped connections).
     Config (env, pydantic-settings/.env per AGENTS.md; key never logged):
     `REG30_PAIL_URL` default `https://pail.tailed2f78.ts.net/mcp`,
     `REG30_PAIL_MODEL` default `gemma-4-e4b-it-ud-q4_k_xl` (exact id via
     `model_list`), `REG30_PAIL_TIMEOUT_S`, key from `PAIL_API_KEY` env or
     `PAIL_API_KEY_FILE` (default `~/.pail_api_key`, tutorial mechanism).
     Any failure -> REVIEW.
   - Prompt built ONLY from R002 metadata (voiceSummary truncated, cap in config).
   - Pydantic-validated output against closed category enum
     (material_order_win, mna, leadership_exit, capex_commissioning,
     credit_rating, regulatory_order, routine_admin, trading_window,
     newspaper_ad, esop_routine, compliance_certificate, ballot_meeting,
     routine_appointment, generic_press_release, other, uncertain);
     any validation/transport failure -> REVIEW (category=uncertain).
   - Confidence < configured threshold (default 0.60) -> REVIEW.
   - Fake/stub classifier injected in tests (no network, no model in CI).
2. `src/nse_rag/manifest.py`:
   - New append-only `classifications` table (doc_id, decision, category,
     materiality, reason, confidence, model, input_sha256, evidence_fields,
     created_at) via `CREATE TABLE IF NOT EXISTS` in existing SCHEMA_SQL.
   - `record_classification(...)`, `classifications_for(doc_id)`,
     `set_status_for_review(...)` helpers; stats keep grouping by status.
3. `src/nse_rag/triage.py` / classifier CLI (`python -m nse_rag.reg30_classifier
   --manifest --limit`):
   - Selects only `doc_type=reg30_event AND status=queued_download`.
   - KEEP: stays `queued_download`, `filter_reason=reg30_keep:<category>`.
   - DROP: `skipped_noise`, `filter_reason=reg30_drop:<category>`.
   - REVIEW: per A016.1. Operator disposition CLI: promote REVIEW ->
     queued_download, or drop REVIEW -> skipped_noise (explicit, reasoned).
   - Resumable/idempotent: rows with a classification at current model+input
     hash are skipped on re-run; `--force` re-classifies queued rows only.
4. `scripts/export_reg30_eval_sample.py`: stratified sample (by desc/category
   cluster + title keywords) -> JSONL with `human_label` left blank plus a
   labelling guide; sampling frame/date range per A016.2.
5. `scripts/evaluate_reg30_classifier.py`: runs the selected PAIL model
   (plus any already-present <=9B comparator from `model_list`; no downloads)
   over the agent-labelled set (stub/offline mode for CI fixtures);
   metrics per R007, reported as agreement with agent labels (A016.2 caveat)
   (KEEP P/R, FN rate, DROP accuracy, REVIEW rate, median/p95 latency,
   peak RSS via `resource.getrusage`; VRAM reported as n/a on unified memory).
   Writes a report JSON; no model is made default-on by this plan.

## P004 Tests (regression-first, CI-safe: no Ollama, no network)
- Unit: prompt-from-metadata (incl. missing voiceSummary -> REVIEW path),
  strict output validation (bad JSON/enum/confidence -> REVIEW), threshold
  -> REVIEW, transport failure -> REVIEW, non-reg30 rows untouched,
  already-indexed rows untouched, audit rows append-only, DROP reason
  persisted, REVIEW disposition transitions, idempotent re-run.
- Integration: end-to-end on a temp manifest (discovered -> triage ->
  classify with stub -> download_queued picks up only KEEP).
- Eval harness on a small hand-labelled fixture set (stub classifier).
- Gates: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`
  (adapt: repo has no mypy/alembic; SQLite DDL is idempotent, no migration).

## P005 Risks
- Metadata thinness (short desc, no voiceSummary on BSE) -> REVIEW-heavy;
  accepted (fail closed), measured in eval, never papered over.
- qwen3:4b reasoning verbosity/latency on M1 -> measured; candidate set per A016.3.
- Status-semantics change to merged F09.1/F09.3 (A016.1) -> gated approval.
- Agent labelling (A016.2 override) risks label/classifier bias overlap;
  mitigated by blind labelling before any model run + REVIEW-for-ambiguous.
- PAIL is a single always-on box: if off/asleep, classifier fails closed to
  REVIEW (by design); operator re-runs when PAIL is up (resumable).

## P006 Acceptance mapping
R001-R008 -> P003.1-P003.5, P004. Production default-on is explicitly NOT in
this plan: after eval, model choice + threshold + enablement return as a
follow-up approval (spec section 7: "before production integration").
No UI -> no headed-demo gate. No migration number (SQLite, linear/append-only).
