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

## 2027-01-01 — Canonical spec moved to docs/feat/F10.7-uint8-vector-evaluation.md; T002+T003 done

- Per operator instruction the spec now lives at `docs/feat/F10.7-uint8-vector-evaluation.md` (approved decisions included: dense-only two arms, fixed muse-ember-1.1 judge). The `docs/027-*` files remain as companions.
- T002/T003 implemented in `scripts/f107_eval_common.py` + `tests/test_f107_eval_common.py` (4 tests pass): corpus loads 38,937 instances; all 116 ground-truth links resolve by (file, index, sha16); quantizer bounds/determinism/clip tested; Recall/MRR/nDCG hand-checked.

## T004 revision (2027-01-01, operator flag: "do we not already have embeddings?")
- Corpus texts already live in `f104_chunks_768` with PAIL trunc768 vectors.
- Verified: 22,498/22,771 unique corpus texts matched by sha16 there; fresh PAIL
  re-embed cosine vs retrieved vector = 0.9999 (same space).
- Full re-embed stopped at 1,064/22,771. Reused retrieved vectors; embedded only
  the 273 missing unique texts via PAIL (64.9s).
- Result: `data/f107_cache/corpus_vectors.npy` 38937x768; quantizer scale
  (q0.999 of |components|) = 0.13926655299961638. Script: `scripts/f107_reuse_vectors.py`.

## T005 done (2027-01-01)
- Built `f107_fp32` and `f107_uint8`: 38,937 points each, optimizer ok.
- Settled disk (re-measured after optimizer green): FP32 201 MB vs uint8 117 MB
  => 41.8% total saving (84 MB); dense-only saving ~90 MB as expected (119.6->29.9 MB raw).
- First disk reading (936 MB FP32) was mid-merge with old+new segments; discarded.

## T006 done (2027-01-01)
- Recall@10: FP32 0.8784 vs uint8 0.8988 (+2.0 pts uint8); MRR@10 0.7926 vs 0.8027.
- Kendall tau top-10 mean 0.9561. Per-category: no category drops under uint8.
- Warm latency p50/p95: FP32 4.59/6.25 ms vs uint8 7.23/9.34 ms (300 searches/arm).
- nDCG can exceed 1 (duplicate chunks with same sha counted per hit); same for both arms.
- Raw: eval/f107-retrieval.jsonl, summary eval/f107-retrieval-summary.json.

## Smoke test (2027-01-01, operator-requested pause)
- Full granite run stopped after 14 answers (kept, resumable in eval/f107-answers-granite.jsonl).
- Smoke: Q001-Q005 (exact_fact_numeric), FP32 top-5 passages, granite vs muse-ember-1.1,
  same prompt/protocol; judged by muse (atomic-fact recall, correctness, faithfulness, numeric).
- Granite: mean fact recall 0.50, Supported 1/5, Partial 3/5, Unsupported 1/5 (abstained Q002;
  muse also abstained Q002 - gold not in top-5). Faithfulness Supported 5/5.
- Muse: mean fact recall 0.69, Supported 2/5 (computed on 4/5 at first read; see log).
- Granite mean latency ~13s/answer (incl. claim check). No errors, citations present.

## Operator decisions (2027-01-01): muse-only, request budget
- Granite phase dropped ("forget granite"). Muse-ember-1.1 (OpenCode Go) is the only answering LLM.
- Budget: 200 answer requests (100 questions x 2 arms) + 20 buffer for failures = 220 HARD CAP
  in code (`BudgetLLM` in scripts/f107_answer_eval.py). Claim-check calls never leave the machine.
- No LLM judge (would burn budget): T009 scoring is deterministic (scripts/f107_score_answers.py).
- Cost estimate: ~2,100 input + ~200 output tokens/request => ~460k tokens for 200 (~510k at 220 cap).
  OpenCode Go is subscription ($10/mo Go) with included allowance; marginal cost $0 within allowance.
  List-price equivalent at typical $1-5/1M tokens = roughly $0.50-$2.50.

## T008/T009/T010 done (2027-01-01)
- Muse answers: exactly 200/220 API calls (0 errors, 0 retries). Mean latency 7.28s FP32 / 7.33s uint8.
- Deterministic scoring: atomic-fact recall FP32 0.5742 vs uint8 0.5725 (drop 0.17 pts);
  numeric match 0.7912 vs 0.7771; abstention recall 0.75 both, precision 1.0 both.
- Adoption bar met (Recall@10 +2.04 pts uint8; fact-recall drop 0.17 <= 2): RECOMMEND ADOPT uint8.
- Report: docs/027-uint8-vector-eval-results.md. Scratch collections deleted.

## Benchmark archive (2027-01-01, operator request)
- Muse answers for both arms + raw retrieval passages archived in git `eval/` for later
  benchmarking reuse: f107-answers-muse.jsonl (200 rows, 100/arm), f107-retrieval.jsonl
  (rankings + top-5 passages/arm), f107-scored-muse.jsonl, summaries, partial granite answers.
