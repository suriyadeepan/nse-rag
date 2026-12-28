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

## 2026-12-28 — Noise issue: why 330K Reg 30 rows queued (audit follow-up)

**Symptom:** of 449,251 rows triage queued for download, 330,300 are `reg30_event`. At ~10.1 chunks/doc that projects 4.54M chunks = **227% of F10's 2.0M cap**. The queue cannot be downloaded as-is; filter tuning must come first (per R5a, this is the audit doing its job, not a harvest failure — 0 windows failed).

**Boilerplate buckets inside queued `reg30_event`** (grouped by clean subject `title`, which is NSE's short `desc`):

| Subject | Queued |
|---|---:|
| Updates (generic) | 44,253 |
| Loss of Share Certificates / Loss of share certificate | 40,404 |
| General Updates | 31,470 |
| Outcome of Board Meeting | 23,849 |
| Press Release | 21,080 |
| Certificate under SEBI (Depositories and Participants) Regs, 2018 | 20,244 |
| Shareholders meeting | 19,376 |
| Disclosure under SEBI Takeover Regulations | 11,012 |
| Newspaper Advertisements | 4,021 |

**Root causes (three, all in existing F09.3 code — not F09.5 regressions):**

1. **Noise-needle wording mismatches.** `config/tier1_filters.json` has `lost share certificate`, but real titles say "**Loss of** Share Certificate**s**" — substring never matches, so only 33 dropped while 40,404 queued. Same pattern: needle `newspaper publication` (44,295 dropped) vs title `Newspaper Advertisements` (4,021 queued).
2. **Harvest-time default pre-empts the materiality gate.** `parse_nse_announcement` maps unmapped announcements to `DocType.REG30_EVENT`, and triage rule "already a Tier 1 doc_type → queued" then waves them through without the materiality-keyword check. Result: generic `Updates`/`General Updates` (75,723 rows) queued on default alone.
3. **Polluted `category` field fragments reporting.** The parser takes `category` from `attchmntText`, which on live NSE payloads is the full company message ("Tata Motors Limited has informed the Exchange about Loss of Share Certificates"), while the short subject is `desc`→`title`. The audit's top-25 category list therefore shows per-company variants of one boilerplate notice instead of one bucket. Group by `title` for noise analysis.

**Impact sizing:** fixing needle wording alone removes ~44K queued. Removing the default-reg30 bypass puts the 75.7K generic updates back through the materiality gate. Even both fixes likely leave >250K queued — still above the ~198K-doc cap-implied budget (2.0M ÷ 10.1) — so F10 probably also needs at least one of: per-year/per-type download scoping, or Gemma Reg 30 classification of the gray zone before download (F09.4 component already exists, default-off).

**Recommended fix order for F10 (deliberately NOT done in F09.5):**
1. Add title-substring noise needles: `loss of share certificate`, `newspaper advertisement`.
2. Stop defaulting unmapped NSE rows to `reg30_event` at parse time; let triage's materiality gate decide.
3. Change audit noise grouping from `category` to `title`.
4. Operational note: `run_triage` only processes `status='discovered'` rows, so re-triaging after a filter change requires first resetting `queued_download`/`skipped_noise` rows back to `discovered` (bulk SQL, operator-approved — a data mutation, not done here).
5. Re-run triage + audit; target ≤ ~198K queued docs before any F10 PDF download.
