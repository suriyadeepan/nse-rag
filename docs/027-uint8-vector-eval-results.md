# F10.7 Results — uint8 vector storage vs FP32 full vectors

Date: 2027-01-01. Spec: `docs/feat/F10.7-uint8-vector-evaluation.md`.
Corpus: 5 sample files, 38,937 chunk instances (22,771 unique texts).
Questions: `eval/nse-rag-EVAL100B.json` (100 questions, 116 gold chunks).
Answering LLM: muse-ember-1.1 only (OpenCode Go), exactly **200 API calls used of 220 cap** (200 answers, 0 failures, 0 retries, no judge calls).

## Headline numbers

| Measure | FP32 (Arm A) | uint8 (Arm B) | Difference |
|---|---|---|---|
| Disk (settled, optimizer green) | 201 MB | 117 MB | **−84 MB (−41.8%)** |
| Recall@10 | 0.8784 | 0.8988 | +2.04 pts (uint8 better) |
| MRR@10 | 0.7926 | 0.8027 | +1.01 pts |
| Atomic-fact recall (answers) | 0.5742 | 0.5725 | −0.17 pts |
| Numeric match (exact_fact_numeric) | 0.7912 | 0.7771 | −1.41 pts |
| Search latency p50 / p95 | 4.59 / 6.25 ms | 7.23 / 9.34 ms | +2.6 ms p50 |
| Answer latency mean | 7.28 s | 7.33 s | same |
| Rank agreement (Kendall tau top-10) | — | 0.9561 mean | rankings nearly identical |

Adoption bar (approved): Recall@10 drop ≤ 1 pt **and** atomic-fact recall drop ≤ 2 pts.
- Recall@10: no drop (+2.04 pts) — **pass**
- Atomic-fact recall: drop 0.17 pts — **pass**

## Recommendation: ADOPT uint8 storage

uint8 storage passes both bars with 41.8% less disk (201 → 117 MB on this corpus;
dense vectors alone shrink 119.6 MB → 29.9 MB raw). No category dropped in retrieval;
answer quality is effectively tied. Caveats: search is ~2.6 ms slower at p50 (negligible
next to ~7.3 s answer latency); answer scoring is a deterministic token-overlap proxy
(no LLM judge, per operator request budget), so small differences (<2 pts) are within method noise.

## Per-category retrieval (Recall@10 / fact recall)

| Category | n | Recall@10 FP32 | Recall@10 uint8 | Fact recall FP32 | Fact recall uint8 |
|---|---|---|---|---|---|
| exact_fact_numeric | 20 | 0.9500 | 0.9500 | 0.7000 | 0.7000 |
| dense_neighbor_disambiguation | 16 | 0.9375 | 1.0000 | 0.6354 | 0.5990 |
| tabular_financial_reasoning | 14 | 1.0000 | 1.0000 | 0.7798 | 0.7619 |
| paraphrased_semantic | 14 | 1.0000 | 1.0000 | 0.7321 | 0.7202 |
| identifier_code_regulatory | 10 | 0.8000 | 0.8000 | 0.6250 | 0.6250 |
| multi_hop_synthesis | 10 | 0.3083 | 0.3083 | 0.0000 | 0.0000 |
| ocr_noisy_multilingual | 8 | 1.0000 | 1.0000 | 0.5417 | 0.6250 |
| abstention_hallucination_trap | 8 | 0.8333 | 1.0000 | 0.1875 | 0.2083 |

Multi-hop is weak in both arms (Recall@10 0.31, all-gold@10 = 0) — a dense-only retrieval
limit, unaffected by storage type. Abstention: recall 0.75 both arms, precision 1.0,
false-abstain rate 15.2% (FP32) vs 14.1% (uint8).

## Method notes / deviations

- Corpus vectors reused from existing `f104_chunks_768` (22,498/22,771 unique texts;
  cosine 0.9999 vs fresh PAIL embed verified); only 273 missing texts embedded via PAIL.
- Quantizer: global affine, scale = q0.999 of |components| = 0.13926655299961638; same map for queries.
- Answers: top-5 passages per arm, `answer_from_passages` protocol; claim-check calls kept local.
- Granite phase dropped by operator after smoke (14 granite answers kept in `eval/f107-answers-granite.jsonl`).
- nDCG can exceed 1 (duplicate chunks sharing a sha counted per hit); identical for both arms.
- Raw data: `eval/f107-retrieval.jsonl`, `eval/f107-answers-muse.jsonl`, `eval/f107-scored-muse.jsonl` (+ summaries).
- Scratch collections `f107_fp32` / `f107_uint8` deleted after this report.
