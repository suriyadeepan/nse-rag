# F09.5 — 5-Year Tier 1 Metadata Manifest Harvest & Audit (Zero PDFs)

- **Branch:** `feat/f09.5-tier1-manifest-5yr` (cut from `main` @ `c55164a`, post-F09.3 + F09.4)
- **Source spec:** `docs/feat/F09.5-manifest_5y.md` (local, gitignored)
- **Goal:** Harvest 5 years (`2022-01-01` → `2026-12-28`) of Tier 1 NSE corporate-filing **metadata only** (all companies in the refreshed `EQUITY_L` universe CSV, ~2,630) into `data/index/manifest.sqlite3`, run offline deterministic triage, and generate a volume/noise audit report to size F10.
- **Explicit non-goals (F10 or later):** zero PDF downloads, zero Gemma Reg 30 LLM classification, zero embedding/Qdrant writes, zero EC2/Terraform changes, zero schema migrations. BSE stays deferred (Akamai 403).

## Requirements

- **R1 Chunked harvest:** `scripts/fetch_nse_filings.py` gains weekly windowing (`--chunk-days 7`, copy the `daterange_chunks` pattern from `fetch_bse_filings.py`), reverse-chronological order (`--order desc`), and an append-only JSONL checkpoint (`--checkpoint`) so a re-run skips completed `[from,to]` windows and inserts 0 duplicates. Dates remain `DD-MM-YYYY`; pacing is 2.5s between requests (2.0s + 25%) with ±10% random jitter to avoid looking robotic/blocking, plus bounded 429/5xx retry. A failed window is NOT checkpointed and the run reports it honestly.
- **R1a Cookie refresh:** NSE session cookies are re-seeded automatically on any HTTP `401`/`403` (before retrying, bounded), and periodically every 50 windows / 10 minutes during chunked runs. A window must never fail solely on stale cookies.
- **R1b Adaptive window splitting:** If a window times out, returns `5xx` after retries, or returns a suspiciously capped row count (warning at `rows >= 2000`), it is bisected recursively down to `--min-chunk-days 1`; completed sub-windows are checkpointed individually and the parent is checkpointed only once both halves complete. A window that still fails at 1 day is reported failed (not checkpointed).
- **R2 Sources per window:** NSE corporate-announcements API (`index=equities`) for every window. The point-in-time RSS feed is skipped in chunked/historical mode (it only ever describes "today"). The financial-results endpoint is used only if a live probe shows it honours historical dates; otherwise financial-result coverage comes from announcements `financial_result` mapping and the gap is recorded (existing A004 Jan–Feb 2025 note stays).
- **R3 Triage unchanged:** Existing Stage 2 (`src/nse_rag/triage.py` + `config/tier1_filters.json`) runs offline over `status='discovered'` rows; exclusions keep `filter_reason`. The 7,614 F001 `exchange_circular` rows must remain intact (triage only touches `discovered` rows).
- **R4 Audit report:** New read-only `scripts/audit_manifest.py` writing Markdown (+ JSON counts to stdout) with: stage totals + drop %; `doc_type × year` (2022–2026) queued counts for `transcript`/`investor_presentation`/`financial_result`/`reg30_event`; the Dec-2026 slice count (`2026-12-01`→`2026-12-28`); top-25 queued Reg 30 categories/subject prefixes and top `filter_reason`s; % queued rows with a valid official `source_url` (`nsearchives.nseindia.com`/`archives.nseindia.com`); projected chunk count at ~10.1 chunks/doc vs F10's 2.0M cap.
- **R5 Invariants:** `data/raw/` stays empty — no Tier 1 row reaches `downloaded`/`indexed`. Re-running with the same checkpoint is a no-op for completed windows. All tests stay offline (`IS_TESTING=1 uv run pytest -q`).
- **R5a Expected first-pass noise:** A high queued `reg30_event` share in `eval/f09.5-manifest-audit.md` is an **expected diagnostic output, not a gate failure** — `config/tier1_filters.json` tuning happens after this audit, before any F10 PDF downloads.
- **R6 Verification tiers:** (1) new offline unit tests for windowing/resume/audit; (2) a 1-week live probe window before the full ~260-window run (separate approval — data mutation outside tests); (3) full harvest in `tmux`, triage, audit generated and reviewed before F10.

## Decisions

- **A017.1 Results endpoint:** probe first; if it ignores historical dates, rely on announcements and record the gap — never fake coverage. `[DECIDED — recommended, pending live probe at T004]`
- **A017.2 RSS:** skipped in chunked historical mode (point-in-time feed). `[DECIDED]`
- **A017.3 Universe snapshot:** refresh `equity_universe.csv` via `sync_universe.py` before triage. Caveat recorded in audit/journal: today's list drops since-delisted companies (survivorship bias) — matching the spec's "all 2630 current `EQUITY_L`" scope. `[DECIDED per spec]`
- **A017.4 Live-harvest gate:** code PR (T001–T003) merges first; the ~260-window live run (T004) is a separate approval after the 1-week probe reports row counts and runtime. `[ESCALATE — approval gate before T004]`
