# Bug: eval script buffered all results in memory — killed granite run lost everything

- **Date:** 2026-12-28
- **Severity:** Medium (data loss of a 20-minute GPU run; no production impact)
- **Component:** `scripts/evaluate_reg30_classifier.py` (F09.4 T007)
- **Status:** Fixed same day (streaming per-row writes); regression test added.

## Symptom
The granite-4.1-8b comparator evaluation ran for ~20 minutes on PAIL
(300 rows, no output file, log contained only the start line), was aborted
to free the GPU for the selected gemma model, and on inspection **no
results existed anywhere**: no report JSON, no results JSONL, no metrics.

## Root cause
`evaluate()` accumulated all 300 per-row results in an in-memory list and
`main()` wrote the results file only after every model finished. stdout
likewise printed metrics only at completion. Any kill/crash/timeout
mid-run therefore destroys the entire run's evidence. The same pattern
(nohup-from-exec-shell death) had already bitten once this session
(tutorial lesson 9); buffering compounded it.

## Fix
- `evaluate()` now accepts `results_path` and streams one JSONL record per
  row (flushed) as classification proceeds; `main()` passes `--results-out`
  through. A killed run now leaves a valid partial-prefix results file that
  `compute_metrics` can score directly.
- Regression test: `tests/test_reg30_eval.py::test_evaluate_streams_partial_results`
  (stub classifier, 3 rows, asserts 3 streamed lines + metrics parity).

## Lesson
Long GPU/remote evals must persist incrementally from row 1. Never buffer
a 20-minute run's only copy in RAM.
