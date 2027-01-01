# F10.7 Journal — uint8-storage vs full-vector (FP32) evaluation

Durable implementation journal: decisions, facts, changes, failures, configuration and
evidence. Task status lives in `docs/027-uint8-vector-eval-todo.md`, not here.

## 2027-01-01 — Spec created (awaiting operator approval)

- Eval set copied to `eval/nse-rag-EVAL100B.json` from `~/Downloads/` (user said `~/Download/`; actual path was Downloads).
- Verified eval metadata: 100 questions, 116 ground-truth links, corpus = our 5 sample files (38,937 chunk instances, delimiter `<<<CHUNK-DELIMITER-9f3a7c>>>`, sha16 of stripped text).
- Background fact motivating F10.7: scalar INT8 quantization measured 2027-01-01 at 282 MB vs 260 MB unquantized on identical twins (originals retained). uint8 *storage* (`datatype=Uint8`) is the variant that discards originals; its quality cost is unknown — that is what F10.7 measures.
- Spec files: `docs/027-uint8-vector-eval-requirements.md`, `-plan.md`, `-todo.md`. No implementation started; awaiting operator approval of the open decisions in requirements.

## 2027-01-01 — Operator approved spec; T001 PAIL probe passed

- Decisions: [1] Option A — dense-only, two arms (FP32 vs uint8-storage). [2] Recommended judge — fixed muse-ember-1.1 for both phases. Spec approved as written.
- T001 evidence: live `model_list` on PAIL contains `granite-4.1-8b-ud-q4_k_xl` and `qwen3-embedding-8b-q4_k_m` (23 models total). Smoke: granite `llm_infer` replied `OK` to a fixed prompt; `PailEmbedder.embed` returned 2×768 dims. Both paths live.
