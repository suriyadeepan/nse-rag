# F09.3 — Tier 1 Corporate Filings: Requirements

Source spec: `docs/feat/F09.3-tier1-corporate-filings.md` (not committed).

## Goal
Harvest BSE/NSE filing **metadata only**, apply deterministic pre-download
triage (universe gate, noise rules, dedup, size bounds), selectively download
Tier 1 PDFs (transcripts, investor presentations, financial results, high-signal
Reg 30 events), and incrementally ingest them into an explicitly selected
local Qdrant backend. F09.1 manifest remains the ingestion-status authority;
Chroma stays the default backend; no EC2/Terraform changes.

## Operator decisions (2026-12-24)
- **A001 Universe:** NSE `EQUITY_L.csv` (securities available for trading),
  Series EQ/BE (~2,000 rows accepted), snapshotted to
  `data/reference/equity_universe.csv` with effective date; refresh via
  `scripts/sync_universe.py`. No invented market-cap ranking.
- **A002 Cross-exchange dedup:** harvest **BSE first, then NSE**. F09.1
  first-seen `upsert_discovered` gives BSE preference; loser is
  `skipped_dup` with `dup_of:<doc_id>`. Never rewrite indexed rows or remove
  Qdrant points to change preferred source.
- **A003 Missing ISIN / size:** fail closed. Missing/invalid ISIN may be
  resolved only by a unique symbol/BSE-scrip lookup in the universe (never
  name guessing), else `skipped_noise` reason `missing_isin`. Unknown reported
  size passes (never treated as 0); known size <5 KB or >50 MB →
  `size_out_of_bounds`.
- **A004 Jan–Feb 2025 NSE results gap:** accepted as missing for
  `financial_result`; documented in journal/coverage output. Announcements
  harvest still covers the period.
- **A005:** add ingest `--limit` (documents, per-run override only).
- **A006:** embedder-space preflight before writing Tier 1 points: probe
  dimension must match the collection (1536) and, when
  `EMBEDDING_EXPECTED_MODEL` is set, the embedder model must match; mismatch
  fails before any point is written.

## Functional requirements
1. `src/nse_rag/universe.py`: load/versioned CSV (isin, symbol, bse_scrip,
   company_name); unique symbol/scrip → ISIN lookups; membership by ISIN.
2. `src/nse_rag/triage.py` + `config/tier1_filters.json`: deterministic rules —
   universe gate (`outside_universe`), hard-drop noise categories, explicit
   Tier 1 category/keyword mapping to `transcript` / `investor_presentation` /
   `financial_result` / `reg30_event`, gray-area materiality keywords for
   generic updates (`non_material_update`), size bounds. Every exclusion keeps
   a `filter_reason`. Triage reads manifest metadata only; never downloads.
   CLI: `python -m nse_rag.triage --manifest --universe --config`.
3. `scripts/fetch_bse_filings.py`: BSE AnnSubCategoryGetData metadata harvest,
   7-day windows, pagination, AttachLive URL (AttachHis fallback at download).
   Metadata only — never downloads PDFs.
4. `scripts/fetch_nse_filings.py`: NSE announcements JSON + RSS + financial
   results; cookie seeding; DD-MM-YYYY → ISO conversion; metadata only.
5. `scripts/download_queued.py`: only `queued_download` records; `--limit`;
   official BSE/NSE hosts only; ≥2s pacing per host, ≤3 retries on 429/5xx;
   stream to `data/raw/<doc_type>/<YYYY-MM>/<doc_id>.pdf`; `%PDF-` magic and
   actual-size validation; SHA-256 dedup → `skipped_dup`; resumable/idempotent.
6. `scripts/sync_universe.py`: refresh the universe CSV from NSE EQUITY_L.
7. CLI: `ingest --incremental --limit N` (both backends); `--backend` override
   already exists (F09.2) and is per-invocation only.
8. `httpx>=0.28,<1` declared as a direct dependency (verified in uv.lock 0.28.1).

## Non-goals
Tier 2/3 sources, table-aware parsing, default-backend switch, EC2/Terraform,
OpenAI Batch, representing the ~64K estimate or 70–85% drop hypothesis as results.

## Acceptance
Fixture-only automated tests (no network/keys); local live smoke on a small
recent window / ~5 Nifty 50 symbols (~50 PDFs across 4 Tier 1 types if
available); Qdrant filtered hybrid query (`doc_type=transcript`) with real
1-based page citations; stage counts reported distinctly.
