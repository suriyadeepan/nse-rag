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
- [x] T005 Both collections built (38,937 pts, optimizer ok). Settled disk: FP32 201 MB
      vs uint8 117 MB (41.8% saving).
- [x] T006 Retrieval eval done: Recall@10 FP32 0.8784 vs uint8 0.8988; tau 0.9561;
      latency p50 4.59 vs 7.23 ms. Raw JSONL in `eval/`.
- [x] T007 CANCELLED by operator: granite dropped (smoke only, see journal).
- [ ] T008 Answer eval: muse-ember-1.1 only, 200 requests hard cap 220 incl. failure buffer.
- [ ] T009 Deterministic scoring (no LLM judge, request budget): atomic-fact token recall,
      numeric exact match, abstention precision/recall, per arm/category.
- [ ] T010 Report in `docs/027-uint8-vector-eval-results.md` with adopt/reject recommendation
      vs approved thresholds; chat summary to operator; journal evidence; delete scratch
      collections after acceptance.
