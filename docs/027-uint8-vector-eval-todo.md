# F10.7 TODO — uint8-storage vs full-vector (FP32) evaluation

Status source for F10.7. One task at a time; check `git status` before each top-level task.
Long runs always under `caffeinate -dimsu` in tmux.

- [x] T001 Probe PAIL: confirm qwen3-embedding-8b embed path and the exact granite 4.1 model
      id for `llm_infer`; record both in the journal. Fail closed if either is missing.
- [x] T002 Corpus loader + sha map: load the 5 sample files, verify 38,937 instances and that
      all 116 ground-truth links resolve. Unit tests.
- [x] T003 uint8 quantizer (global affine scale, clip, round) + query-side map. Unit tests
      for bounds/determinism; record chosen quantile and scale in the journal.
- [x] T004 Corpus vectors cached (38,937 × 768): reused existing `f104_chunks_768` PAIL
      vectors (22,498/22,771 unique; cosine 0.9999 verified), embedded only 273 missing via PAIL.
- [ ] T005 Build `f107_fp32` and `f107_uint8` collections from the cached vectors; wait for
      optimizer green; record per-collection disk bytes.
- [ ] T006 Retrieval eval: Recall@1/3/5/10, MRR@10, nDCG@10, multi-hop all-gold, per-category,
      A-vs-B Kendall tau; warm latency p50/p95 per arm. Raw JSONL to `eval/`.
- [ ] T007 Answer eval phase 1: granite 4.1 (PAIL) on both arms, resumable per-question JSONL.
- [ ] T008 Answer eval phase 2: muse-ember-1.1 (OpenCode Go) on both arms, same passages.
- [ ] T009 Judge + score: atomic-fact recall, correctness, faithfulness, numeric exact match,
      abstention precision/recall, per arm per LLM.
- [ ] T010 Report in `docs/027-uint8-vector-eval-results.md` with adopt/reject recommendation
      vs approved thresholds; chat summary to operator; journal evidence; delete scratch
      collections after acceptance.
