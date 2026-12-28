# F09.7 Plan — Tier 1 Pilot: 100 PDFs

## Steps
1. Branch `feat/f09.7-pilot-100pdfs`. Backup real manifest to `data/index/manifest.sqlite3.bak-f097-pre-reset`.
2. PAIL preflight: `--list-models` shows `gemma-4-e4b-it-ud-q4_k_xl`.
3. Pilot code (tested offline):
   - `run_classification(doc_ids=...)` + classifier CLI `--doc-ids`.
   - Downloader CLI `--doc-ids`, `--pace-seconds 2.5`, `--jitter-pct 10`.
   - `scripts/select_pilot_sample.py`: seed 20261228, writes `eval/f09.7-sample.json` + doc-id lists.
   - `scripts/check_pilot_text.py`: PyMuPDF text check per downloaded file -> `eval/f09.7-text-check.json`.
4. Real reset: `retriage_manifest.py --apply` (dry-run count first) -> triage `nse_rag.triage` with `data/reference/equity_universe.csv` -> verify counts.
5. Sample 100. Save sample file before any live step.
6. Live Gemma: classifier `--ambiguous-only --doc-ids eval/f09.7-reg30-docids.txt`.
7. Live download (tmux): `download_queued.py --doc-ids eval/f09.7-sample-docids.txt --pace-seconds 2.5 --jitter-pct 10 --root data/raw`.
8. Text check. Build `eval/f09.7-pilot-audit.md` (+ JSON): stage counts, Gemma latency/errors, download results, text results, per-stage time, failure patterns.
9. Full test suite green. Ruff on touched files. Journal. PR. Merge only after live run done and report reviewed in PR.

## Decisions
- A019.1 Real reset on real manifest: YES (user, 2026-12-28). Backup first.
- A019.2 Small pilot code: YES (user).
- A019.3 Live-100-before-merge gate: YES (user emphasized 2026-12-28).
