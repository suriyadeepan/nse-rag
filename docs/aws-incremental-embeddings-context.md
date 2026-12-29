# AWS Incremental Embeddings — Context Summary (from `docs/` only)

Purpose: background needed to design your idea — a local script running
24/7 that walks backwards one week at a time:
**manifest -> metadata filter -> download -> content filter -> chunk ->
embed -> upload to cloud.**
Everything below is taken from the journals/plans in `docs/` (feature
numbers cited). No code was read for this summary.

## 1. The pipeline stages already exist (built one week at a time)

| Stage | Status per docs | Evidence |
|---|---|---|
| Harvest metadata (13 sources) | Done, 2020+/2022+ windows | `020-tier23-manifest.md`, `015-tier1-corporate-filings.md`, `018-tier1-filter.md` |
| Manifest (single SQLite ledger) | Done, source of truth | `013-schema-manifest.md` |
| Metadata filter (rules + Gemma) | Done, proven on 1 week | `021-metadata-filtering.md` (F10.1) |
| Download PDF/HTML | Done, proven on 1 week | `022-download-selected-pdfs.md` (F10.2) |
| Content filter (rules + Gemma) | Done, proven on 1 week | `023-content-filtering.md` (F10.3) |
| Chunk + embed + index | Done **only for old F001 corpus** (7,548 docs / 36,853 chunks) | `001-nse-rag.md`, `014-qdrant-storage.md` |
| Cloud serving (EC2 + API) | Done for F001 index, resting stopped | `007`–`011` journals |

Key point: F10.1–F10.3 were **deliberately run on one week only**
(2026-12-21..29) as a live proof. Going backwards week by week is new
bulk work, not new mechanisms — each stage script must be re-run per
week window, which they already support via `--start/--end` dates
(F10.2/F10.3 audits use window arguments).

## 2. Corpus scale (from docs)

- Local manifest now holds ~1M discovered rows (`013`, `020` journals);
  most are pre-filter noise (`skipped_noise` was 585k after one filter pass).
- F10.1 on one week: 1,054 eligible -> 539 keep. F10.3 final: **518 keep**
  of 539, estimated ~4,040 chunks for that one week (`023`).
- F001 indexed corpus: 7,548 docs -> 36,853 chunks (`001`, `014`).
- Docs expect growth to **~1M chunks** total (`014`): "fp32+HNSW in RAM
  is not viable on small instances — on-disk vectors + scalar (INT8)
  quantization expected to become mandatory; gated on a benchmark."
- Chunking rule (F001): LlamaIndex `SentenceSplitter`, 500 tokens,
  50 overlap, one PDF at a time, citations = doc id + real PDF page
  number (`001`, `journal.md`).

## 3. Embeddings — the hard constraint

- Embeddings come from a **local LAN server** (operator machine network),
  model `default`, dim 1536, after trials of 4096-dim and other models
  (`014`). A larger qwen3-8b was a *candidate only, never adopted* (`013`).
- **EC2 cannot reach the LAN embedding server** (`014`, explicit):
  "F09.2 delivery is local-only, EC2 deployment is a later approved step."
  Same applies to PAIL/Gemma (local server, `021`–`023`).
- Consequence for your design: **chunk+embed must run locally** (your
  24/7 local script fits), and only finished vectors upload to AWS.
  Alternative (embedder on EC2 or cloud API) is a new decision — docs
  record the F001 corpus embed cost was tiny (~$0.24 at OpenAI prices
  for 36,853 chunks, `001`), but that was the old model.
- Speed measured: full 36,853-chunk migration took ~1.5–2h at
  ~5 chunks/s on the local embedder (`014`). At 1M chunks that is
  ~55 hours of pure embedding — plan pacing accordingly.
- Changing model/dim later = full re-embed; vectors are **not
  interchangeable** across models (`014`). Pick once, carefully.
- Qdrant point IDs are deterministic (UUIDv5 from doc+page+ordinal,
  `014`), so re-uploading the same chunk is idempotent — important for
  a resumable 24/7 loop.

## 4. AWS infra that already exists (docs 007–011)

- One EC2 instance: **t3.small, ap-south-1**, Elastic IP, 12 GiB
  encrypted EBS data volume at `/mnt/nse-rag-data`, key-pair SSH only
  (port 22 open-to-world was an explicit operator override, `007`).
- App runs as a Docker container from **ECR** (`nse-rag` repo,
  immutable tags), bound to loopback, reached via SSH tunnel or later
  Caddy HTTPS public API (`008`, `011`). Resting state documented as
  **stopped** to save cost; Elastic IP still charged idle
  (~$0.005/hr, `011`). Stop/start changes public IP unless EIP held.
- Secrets live in **AWS Secrets Manager** (`nse-rag/openai-api-key`,
  `nse-rag/cohere-api-key`); EC2 role may only `GetSecretValue` on
  `nse-rag/*` (`007`). **Never copy `.env` to EC2** — recorded incident.
- A snapshot of the data volume exists and restore was tested (`009`).
- **Qdrant on EC2 is NOT deployed yet.** `014` shipped a docker-compose
  (loopback 6333) and left "EC2 deployment" as follow-up T009. Default
  backend in `014` remained Chroma; Qdrant Gate B passed only narrowly
  (1–2 of 24 queries regressed) and was accepted by operator deviation.
- Cost actuals were never obtained (operator IAM lacks billing APIs) —
  docs record formulas only, actuals marked BLOCKED (`009`). Do not
  invent $ figures; measure after first real upload week.
- Caution recorded: never run concurrent `terraform apply` sessions —
  it caused repeated client-initiated instance stops (`011`).

## 5. Manifest = the local source of truth

- One SQLite ledger (`data/index/manifest.sqlite3`) tracks every doc:
  discovered -> downloaded -> indexed / skipped / failed (`013`).
  `indexed` is set **only after** vectors are actually persisted —
  fail-closed (`013`, `journal.md`).
- Weekly-loop design implication: the local manifest already knows, per
  doc, filter/download/content states (`021`–`023` write append-only
  classification rows + `raw_meta_json` fields, never overwrite earlier
  reasons). Your loop adds one more state (chunked/embedded/uploaded)
  the same way. Backups before bulk writes are the established pattern
  (`bak-f096` … `bak-f103-pre-content`).
- Every stage so far is resumable/idempotent: skip rows that already
  have a disposition, checkpoint JSONL files, never re-bill Gemma or
  re-download (`020`–`023`).

## 6. Hard lessons that shape the 24/7 loop (all from docs)

- **Pacing**: portals block fast clients. Live pace is 2.5s ±10%
  jitter (`022`); NSE needs cookie re-seeding (`020`). Speeding up
  silently is forbidden in project rules.
- **CRISIL cannot be script-downloaded** (captcha/paywall; full text is
  a paid report). Workaround that worked: operator pastes a snippet in
  logged-in Chrome, files import with heading-match verification
  (`022`, `crisil-browser-discovery.md`). A 24/7 loop must treat CRISIL
  weeks as "metadata + factsheet-import needed", not plain downloads.
- **No human file review, ever** (`019`, AGENTS.md): agent dispositions
  REVIEW rows itself by reading content (`023` A001).
- **Long runs**: >20 min jobs must be caffeinated on macOS (idle sleep
  froze background work — `journal.md` era lesson, now a rule).
  Progress is read from DB counts, not log tails (output buffering).
- **Copy-proof first**: prove each new bulk stage on a manifest copy
  with a small live sample before the real run (`019`–`023` pattern).
- **Gemma fail-closed**: errors/malformed -> REVIEW, never silent
  keep/drop; measured ~1.9% metadata error rate, 0% in F10.3 bulk
  (`021`, `023`). PAIL bugs go to `~/repo/pail/docs/pail-bugs.md`.
- Coverage gaps are recorded, never hidden: CARE per-company history
  deferred (`020`), SEBI order full text missing where only landing
  pages exist (`022`/`023`: 8 SEBI HTML dropped as title-only).

## 7. What is NOT built yet (the real work in your idea)

1. Chunk+embed stage for F10.3 KEPT docs (F10.3 explicitly stopped
   before chunking; only F001 was ever chunked).
2. Upload path local -> AWS: Qdrant remote upsert from the local script
   (needs Qdrant running on EC2 first — T009 follow-up) *or* vectors
   staged via S3/files and loaded on EC2. Docs have no decision here.
3. Cloud-side state: EC2 Qdrant point count vs local manifest
   `indexed` count reconciliation (pattern exists: `/health` reports
   both separately in `014` design).
4. A week cursor/backup discipline for the backwards loop: start date,
   stop date (2020-01-01 per `020` window decision; Tier-1 parity
   2022+ debated, 2020–2022 backfill already harvested), per-week
   audit like `eval/f10.3-content-audit.*`.
5. Instance sizing for ~1M chunks on t3.small (2 GiB RAM): docs flag
   on-disk vectors + INT8 as likely mandatory (`014`) — benchmark gate.
6. A Qdrant API-key secret (new Secrets Manager entry) if Qdrant is
   exposed beyond loopback; today nothing cloud-side accepts uploads.

## 8. Decisions you still need to make

- **Embedder stays local?** (docs strongly imply yes: EC2 can't reach
  LAN; upload vectors only.) If local dies, loop pauses — accept?
- **Upload target**: Qdrant directly on EC2 (finish T009) vs S3 staging.
- **Instance size/cost mode**: keep t3.small + stopped-when-idle, or
  bigger always-on for 1M chunks? Billing actuals blocked (`009`) —
  first week live will give real numbers.
- **Backwards order**: newest week first (freshest data indexed first)
  vs oldest first? Your idea says backwards from today — matches
  "most useful first" if you stop early.
- **HTML in chunking**: F10.3 KEPT includes 230 HTML docs (CRISIL
  factsheets, India Ratings press releases). Chunking was designed for
  PDF pages with page-number citations (`001`) — HTML page=1 convention
  needs confirming before embed.
- **Re-embed policy** if model changes mid-loop: full rebuild vs new
  collection side-by-side (vectors not interchangeable, `014`).

## 9. Doc map (where each fact above lives)

- Corpus + chunking basics: `docs/001-nse-rag.md`, `docs/journal.md`
- AWS EC2/EIP/EBS/Secrets/ECR: `docs/007-aws-infrastructure.md`
- Container + EC2 deploy: `docs/008-containerized-application.md`
- Ops, snapshots, stop/start, cost gaps: `docs/009-runtime-operations-cost.md`
- Private/public API access: `docs/010-private-network-access.md`, `docs/011-public-api-access.md`
- Manifest ledger: `docs/013-schema-manifest.md`
- Qdrant migration, embedder, 1M-chunk warning: `docs/014-qdrant-storage.md`
- Harvest scale + windows + gaps: `docs/015-tier1-corporate-filings.md`, `docs/018-tier1-filter.md`, `docs/020-tier23-manifest.md`
- Filter/download/content stages: `docs/021-metadata-filtering.md`, `docs/022-download-selected-pdfs.md`, `docs/023-content-filtering.md`
- CRISIL blocker detail: `docs/crisil-browser-discovery.md`
