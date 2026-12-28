# F09.5 Journal — 5-Year Tier 1 Metadata Manifest Harvest & Audit

## 2026-12-28 — Plan (pre-approval)

- Branch `feat/f09.5-tier1-manifest-5yr` cut from `main` @ `c55164a`. Source spec: `docs/feat/F09.5-manifest_5y.md`.
- Preflight: 123 tests pass offline; manifest has 7,614 F001 `exchange_circular` rows, 0 Tier 1 rows; triage touches `discovered` rows only, so F001 rows are safe by construction.
- Deviations from source spec, recorded for approval: (1) RSS skipped in historical chunked mode; (2) financial-results endpoint is probe-gated — current code passes no dates, so historical support is unverified; (3) live harvest (T004) is a separate approval gate after a 1-week probe.
- Decisions: A017.1–A017.4 in `docs/017-tier1-manifest-5yr-requirements.md`.

## 2026-12-28 — T001–T003 implemented (pending commit)

- `scripts/fetch_nse_filings.py`: `--chunk-days`, `--order`, `--checkpoint` JSONL resume; cookie re-seed on `401`/`403` (bounded, inside `_get_json`) + periodic refresh every 50 windows / 10 min; adaptive bisection on failure/timeout/`5xx` and on `rows >= 2000` cap warning down to `--min-chunk-days 1`, sub-windows checkpointed individually, parent only after both halves complete. RSS skipped in chunked mode; results endpoint only via `--include-results`.
- `scripts/audit_manifest.py` (new): read-only (SQLite `mode=ro`) — stage totals, queued `doc_type × year`, Dec-2026 slice, top-25 Reg 30 categories + filter reasons, official-URL %, chunk projection vs 2.0M cap. Smoke-run against the live manifest (7,614 rows) produced a correct report without mutating it.
- Tests: `tests/test_nse_fetch.py` (windowing, DD-MM-YYYY, resume, bisect-on-failure, min-size failure, row-cap bisect, periodic + auth cookie refresh) and `tests/test_audit_manifest.py`. Full suite: **138 passed** (`IS_TESTING=1 uv run pytest -q`). Ruff clean on new files; pre-existing baseline findings in `fetch_nse_filings.py` untouched.
- Recorded per approval: high first-pass Reg 30 queued share in the audit is expected/diagnostic, not a gate failure (R5a); filter tuning follows the audit.
- Next: T004 approval-gated live probe (1 week) before the full ~260-window harvest.

## 2026-12-28 — T004 1-week live probe: bug found and fixed

- Pacing change (operator instruction): default delay 2.0s → **2.5s (+25%)**, each delay jittered **±10%** via `jittered_delay()`; committed `c318098` with a simple-plain-English communication rule added to `AGENTS.md`.
- **Probe run** (`2026-12-22..2026-12-28`, chunked/desc, checkpoint on): fetched **2,298 rows in ~15s**, 0 failed. The 7-day window hit the `rows >= 2000` warning and correctly bisected into `25–28 Dec` (469) + `22–24 Dec` (1,829); halves sum exactly to the parent total, so no truncation in this window. Extrapolation: ~2,300 rows/week × ~260 weeks ≈ **~600K metadata rows** over 5 years (market-wide, mostly noise — triage will cut most).
- **Bug found by the probe:** real NSE rows carry `an_dt` like `28-Dec-2026 00:56:46` (date **with time**), ISIN as `sm_isin`, company as `sm_name`. The old parser missed all three → `filing_date`/ISIN came back empty, which would have made triage drop everything as `missing_isin`. Fixed in `parse_nse_announcement`/`nse_date_to_iso` with a regression test using a real payload shape; `audit_manifest.py` official-host check now also accepts `*.nseindia.in`. The 2,298 probe rows were repaired in place from their saved `raw_meta_json` (2,298/2,298 now have date + ISIN).
- Doc-type mix of the probe week (pre-triage): reg30_event 2,216, investor_presentation 59, financial_result 20, transcript 3 — consistent with R5a (high Reg 30 share is expected first-pass noise).
- The undated results endpoint was **not** probed in this run (chunked mode skips it); `financial_result` rows already arrive via announcements.
- Next: operator decision on the full ~260-window run (T004 rest).

## 2026-12-28 — Full harvest + triage + audit complete (T004)

- **Harvest:** all 261 weekly windows, **0 failed**, exit 0 (`fetched=840281 inserted=837960 skipped_dup=61279` for the full run incl. probe week). Largest weeks auto-bisected at the 2,000-row warning; sub-window sums matched parents.
- **Universe refreshed:** 2,635 `EQUITY_L` entries.
- **Triage (offline, ~1 min):** queued_download **449,251**, skipped_noise **329,728** (+61,322 skipped_dup at insert). Top drop reasons: `outside_universe` 212,324 (today's list — survivorship caveat A017.3), newspaper publication 44,295, trading window 30,942.
- **Audit** (`eval/f09.5-manifest-audit.md`): queued by type×year — transcripts 13,865; presentations 64,959; financial results 40,127; reg30_event **330,300**. Dec-2026 slice: **4,560 queued**. Official-URL validity 98.62%. Chunk projection at 10.1/doc = **4.54M vs 2.0M cap (227%)** — F10 cannot download everything queued.
- **Key diagnostic (expected per R5a):** queued Reg 30 is dominated by boilerplate — thousands of "Loss of Share Certificates" notices (top categories are per-company variants of the same notice; the current noise needle `lost share certificate` does not match `Loss of Share Certificates`). Filter tuning (`config/tier1_filters.json`: add `loss of share certificate(s)`, reconsider the parser's default-to-reg30 for unmapped rows) is the first F10 task, **before** any downloads. Not done here — audit-first was the plan.
- F001 preservation verified: 7,548 indexed + 23 downloaded circulars unchanged.
