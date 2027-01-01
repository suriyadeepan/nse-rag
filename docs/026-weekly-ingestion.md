# F10.6 Journal — Automated Weekly Ingestion & AWS Upload

## 2026-12-30 — Start
- Spec `docs/feat/F10.6-automated-weekly-ingestion.md` updated from F10.1–F10.5 journals + `docs/journal.md`; A01–A05 approved by user ("yes to A01-05"), then `$autopilot docs/feat/F10.6`.
- Branch `feat/f10.6-ingest` from main `31e6b02`. Pre-existing dirty tree (eval logs, `data/pdfs/`, `docs/user/` ignored) left untouched; stage only F10.6 files.
- Demo guide written first: `docs/026-f106-user-demo.md` (Steps 1–5; Step 5 `/ui` acceptance = merge gate, no merge before user happy).

## 2026-12-30 — Build done (offline), live demo gated
- `manual_queue.py`: `manual_jobs` table in same manifest DB, 9 spoon-feed categories, idempotent create, PENDING→IN_PROGRESS→RESOLVED→RETRY→COMPLETED.
- `api.py`: `POST /api/ingest` (Bearer, 768-dim check, batched upsert), `GET /man-job-queue` + `/api/manual-jobs` (404 unless `NSE_MANUAL_QUEUE_PAGE=1`; server-rendered cards, steps, Copy button, safe source links). `qdrant_store.upsert_points` (dim-validated, 256 batches).
- `scripts/ingest_range_f106.py`: run (`--start/--end`/`--week`, stages = existing F10.1–F10.4 scripts, then failure scan → manual jobs, optional AWS upload with count check), `status`, `queue list/show/retry/retry-ready/resolve`; audit `eval/f106-ingest-audit.{md,json}`.
- Tests: 6 new in `tests/test_manual_queue_f106.py`; full suite **250 passed** (`IS_TESTING=1 uv run pytest -q`). Ruff: new files clean; `api.py`/`qdrant_store.py` errors identical to main baseline (10 pre-existing).
- Copy-proof probe on manifest copy: demo week 2026-12-14..20 eligible=1329, deterministic KEEP=235/DROP=19/GEMMA queue=1075 (dry, skip-gemma); real manifest in-range: queued_download=606, needs_review=612. Failure scan on copy: 0 jobs in range. Copy deleted.
- NEXT (gated): live demo week needs EC2 spin-up + image deploy with reviewed Terraform plan approval (A05), then user demo Steps 1–5 (`docs/026-f106-user-demo.md`); merge only on user happy.

## 2026-12-30 — Live demo week run (gates passed by operator approval)
- Operator approved live stage + reviewed Terraform plan (1 change: SSH SG CIDR 120.56.211.237→120.56.169.134/32, 0 add/0 destroy); applied, EC2 started, Qdrant autostart verified 12,208 pts.
- Pre-deploy snapshot `f104_chunks_768-...-2026-12-30-00-58-55-1.snapshot` (148,570,112 B) → S3 `pre-f106-deploy/f106-predeploy.snapshot` verified.
- Image `nse-rag:d773d19` built on PAIL, published ECR (digest f08232fa…), demo container `nse-rag-f106demo` loopback :18001 + `f106net`, Caddy proxy swapped 8000→18001 (backup `/etc/caddy/Caddyfile.f106demo-backup`); prod container untouched. Throwaway demo token generated on EC2 (env-file, deleted after start; token only in `~/.f106-demo-token` on Mac, 600).
- Live smoke (`/api/ingest`): 1-pt UUID point OK (12,208→12,209); found Qdrant rejects non-UUID ids with 500 → fixed to 400 in code (`947a25c`, not in deployed image; real ids UUIDv5 so pipeline unaffected). NOTE: first smoke "delete" hit Mac local Qdrant (same :6333), AWS point lingered until correctly deleted via EC2 tunnel — final exact count 14,126 confirmed, smoke scroll empty.
- Pipeline (caffeinated tmux, manifest backup `bak-f106-pre-ingest`): stage1 Gemma 1075 calls; stage2 downloads selected=558; stage3 content: keep=178, review=421, dup=6, drop=1 (of 606); stage4 chunk/embed: 178 docs, 1,918 chunks, 0 failed.
- Auto-upload v1 FAILED: Broken pipe on first 256-pt batch. Root cause: Caddy site-level `request_body max_size 64KiB` (413 for >64KiB; smoke 17KB passed). Even 32-pt (~470KB) failed pre-fix. Fix (EC2 Caddyfile, backup `Caddyfile.pref106ingest`): removed site-level limit; `@ingest` handle 16MB, generic handle keeps 64KiB. Verified: 200KB ingest passes (422 on dummy), query path still 413.
- Upload retry OK: client batches of 32 points (~0.47MB, ~14.3KB/pt), per-batch retries (`f106-upload` fix committed). Server log timing: 60 batches, 18.7s span, median 0.32s/batch (~10ms/pt). Result: 178 docs / 1,918 points upserted, AWS exact count 14,126 = 12,208 + 1,918.
- Manual queue: 193 PENDING, all `crisil_browser_import` (expected; browser snippet path). 421 content_review rows are agent-disposition work (F10.3 pattern), not user file review.
- NEXT: user demo Steps 1–5 (`docs/026-f106-user-demo.md`) — local `/man-job-queue` page, one CRISIL card end-to-end, then 5 `/ui` questions on new docs. Merge only on user happy. EC2 stays up until then.
- Agent-review wiring: `disposition_reviews_f103.py` (F10.3 A001: words>=1000 keep, <100 drop) now runs as orchestrator stage between content filter and chunk/embed (commit on branch). Demo-week REVIEW disposition: 413 dropped (<100 words, title-only shells), 7 kept (>=1000 words), 1 still review. Re-run: +7 docs, 211 chunks, uploaded; AWS 14,126 -> 14,337 exact.
- Demo container fix: first demo start missed `EMBEDDING_BASE_URL`/`EMBEDDING_MODEL` (defaults point at LAN PAIL 192.168.1.39) -> queries failed/hung in UI. Restarted demo container with OpenCode endpoint env; token rotated (new token only in Mac `~/.f106-demo-token`); live query verified 200 OK. Operator confirmed "demo works" at /ui.
- Merge gate still open: operator has not yet done manual-queue browser step (one CRISIL card) nor final happy confirmation. Do not merge until then (spec §7/R006).
- CRISIL title-lane decision (operator, 2026-12-30): CRISIL PDFs are not public; title+company+rating+date is useful, so keep each qualifying CRISIL row as ONE chunk (text includes filing date), drop rows without company name or credit-rating signal. Added to earlier filter steps (lane runs after metadata filter, before download) in addition to content stage. CRISIL removed from manual queue (nothing to download). Implemented `scripts/crisil_title_chunks_f106.py` + orchestrator wiring + scan exclusion; 8 offline tests pass.
- CRISIL title lane live run: first pass over-scoped (all crisil-ish rows incl. noise/review, 306 pts) — stopped, wrong-scope local points deleted + marks superseded (243 rows, verified vs pre-lane backup), lane scoped to status queued_download/failed only. Final: 182 title chunks created, 11 dropped (no company/rating), 193 crisil manual jobs completed → manual queue pending=0. Uploaded via orchestrator: AWS 14,337 → 14,519 exact. One crash fixed en route (dropped-tuple unpack, committed).
- MERGE GATE PASSED (2026-12-30): operator ran /ui demo on new data, confirmed "demo works" multiple times and final "alright then. demo works; merge". Branch merging to main; demo teardown after (Caddy restore, demo container/network removed, EC2 stopped, EBS kept).

## 2026-12-30 — What we learned (F10.6 close-out)

### Pipeline — one command works end to end
- One script now runs the whole week: filter -> CRISIL title lane -> download -> content filter -> agent review -> chunk/embed -> AWS upload -> audit. It skips done work, so a re-run after a crash is safe.
- CRISIL title chunks are automatic: fresh weeks make them with no manual step. Only rows already waiting to download (or failed) qualify, and the title must have a company name plus a rating word. Bad titles are dropped and recorded, not queued for a person.
- Agent review is automatic in the pipeline: long text (>=1000 words) kept, tiny text (<100 words) dropped. Only the middle band stays for the agent to read one by one. No file ever waits for the user to look at it.
- Manual queue is only for real download problems, now that CRISIL left it. Demo week ended with 193 jobs total, 0 pending.

### Upload to cloud — small batches, big lesson
- Send 32 points at a time (~0.47 MB, 14.3 KB per point, ~0.32 s per batch). Bigger batches looked faster but broke more.
- Hidden blocker: the web server (Caddy) had a 64 KiB body limit. Small test uploads passed, real ones died with "broken pipe". Fix: 16 MB limit only for the uploads path, 64 KiB stays for everything else. Teardown put the old Caddyfile back — this fix must be re-added before the next upload (or upload through a private tunnel).
- Bad point IDs (not UUID format) gave a 500 error. Code now returns 400, but the live image on EC2 is older than that fix. Rebuild the image from main before the next deploy.
- Local Mac also runs Qdrant (vector store) on the same port 6333. A test delete once hit the Mac copy by mistake. Always use a different tunnel port (16333) for the cloud copy.

### Cloud demo — two traps
- Query embedding defaults point at the home PAIL server (192.168.1.39). The cloud cannot reach it, so the demo page spun forever. Cloud containers must set the OpenCode embedding web address and model name at start.
- Demo login token: make a throwaway token on the server, store it only on the Mac (file `~/.f106-demo-token`, never printed or committed), delete temp files on the server. The local `.env` key is NOT the OpenCode key — do not reuse it.

### Safety habits that worked
- Backup the manifest (SQLite file) and take a Qdrant snapshot to S3 before every live run. The CRISIL lane's first run grabbed too many rows; the backup let us undo it cleanly and prove nothing wrong reached the cloud.
- Count points on the cloud after upload. Demo week: 12,208 (old) + 1,918 + 211 + 182 = 14,519 exact, zero old circulars mixed in.
- Scope filters tight. The CRISIL lane bug was "all crisil-like rows" instead of "rows waiting to download". Narrow scope first, widen later.
- Long runs (>20 min) run under `caffeinate` so the Mac does not sleep and freeze them.

### For the next weekly run
- Spin up EC2, check its public IP has not changed (update Terraform vars if it has, plan reviewed first), re-add the Caddy uploads limit (or tunnel), rebuild image from main, fresh demo token if needed, then one command:
  `F106_API_TOKEN=$(cat ~/.f106-demo-token) uv run python scripts/ingest_range_f106.py --start YYYY-MM-DD --end YYYY-MM-DD --aws-url https://15.207.74.20`
- Still open (small): 1 demo-week row in the middle band awaiting agent read; prod container cut-over decision not yet made (prod untouched).

## 2026-12-30 — Three-script flow + agent-review gaps closed (post-merge follow-up)

- Built the operator 3-script flow: `scripts/f106_1_spin_up.sh` (IP check with Terraform plan gate, EC2 start, permanent Caddy @ingest 16MB fix via `f106_caddy_patch.py`, demo container create/reuse with throwaway token generated on EC2 by `f106_mkenv_ec2.py`, loopback+public verification with retries), `scripts/f106_2_upload_week.sh` (manifest backup -> pipeline -> cloud count before/after via demo loopback health), `scripts/f106_3_demo.sh` + `f106_demo_questions.py` (5 questions made from the week's new docs, each test-asked against the cloud /api/query, only answering ones kept). Tutorial: `docs/tutorial-026-three-script-upload.md`. Tests: `tests/test_f106_scripts.py` (7 passed; full suite 256 passed at spin-up verification).
- Live-verified script 1 twice (fresh-create path hit a startup race -> 502; fixed with retry loops + `ssh -n`; reuse path clean). EC2 was started for this work; Qdrant autostart 14,519 pts.
- **Gap found (operator question): Gemma REVIEW rows received NO agent review.** filter_week marks them needs_review; downloader takes only queued_download; disposition_reviews_f103 only reads post-download content_review. Fix: `scripts/disposition_gemma_reviews_f106.py` — agent disposition BY METADATA before download (generic-titled press releases incl. title==company-name-only rows, and routine_admin -> drop recorded `agent_meta_drop:<cat>`; material categories -> promote `agent_meta_keep:<orig>` into download/content/agent-text chain). First live pass caught a miss (company-name-only titles promoted, 417) -> tightened rule (title==company -> drop): dropped 237, promoted 96 (plus 63 dropped in pass 1; total metadata drops 300 incl. routine_admin).
- **Gap found (operator question): content middle band (100-999 words) was never read.** Fix: `scripts/agent_read_reviews_f106.py` — prints texts for agent read, `--apply eval/agent-read-decisions.json` records keep/drop with reason (prev preserved, classification row model=agent_review). Wired into orchestrator (applies decisions file if present, else prints awaiting-read rows; undecided rows stay unchunked, never manual-queued for humans). This week: exactly 1 middle-band row (AYM Syntex amalgamation, 262 words) — agent read found garbled custom-font extracted text -> content_drop with recorded reason.
- Previous week live run (2026-12-07..13) via script 2: eligible 1304 -> Gemma keep271/drop284/review480; downloads 321 ok; content+disposition; chunk/embed; uploads verified exact twice: cloud 14,519 -> 18,276 (+3,757) -> 18,304 (+28: CRISIL lane 9 + promoted keeps) -> resume re-run 18,304 -> 18,304 exact (idempotent). Week totals: indexed 374 docs / 3,785 chunks locally = cloud week points exact. Manual queue: 6 pending, all real download blocks (http_blocked x5, thin_html x1) — agent work, no user-review items; CRISIL none.
- Manifest already contains 2020-2026 metadata+URLs (operator-confirmed): NO fetch/harvest step in the 3-script flow by design; any week in range works.
- EC2 left RUNNING after this follow-up for the script-3 demo; re-run script 1 to restore prod routing, stop instance when demo accepted.

## 2026-12-30 — Agent answer model switched to muse-ember-1.1 (operator decision, permanent)

- Operator decision: replace `gpt-4.1-mini` with OpenCode Go's `muse-ember-1.1` FOREVER for agent work (grounded answers + claim validation in `src/nse_rag/answer.py`; same pattern as question generation/demo answering). Recorded as a standing rule in `AGENTS.md`.
- Implementation: llama-index's OpenAI LLM rejects unknown model names, so answers now go through a small `_OpenCodeGoLLM` adapter (plain openai SDK, `complete(prompt) -> .text`, the only surface `answer_from_passages`/`_validate_claims` use). Endpoint `https://opencode.ai/inference/go/openai/v1`, key from `OPENCODE_API_KEY` (fallback `EMBEDDING_API_KEY` secret on EC2), base overridable via `ANSWER_BASE_URL`.
- Live lesson: OpenCode Go chat models require an `x-opencode-session` header (400 "missing x-opencode-session" without it); adapter sets a per-client UUID session header. Verified end-to-end locally: `_default_llm().complete(...)` -> `OK`.
- Tests: `tests/test_answer.py` updated (`ANSWER_MODEL == "muse-ember-1.1"`), 8 passed.
- Deploy note: EC2 demo image (`nse-rag:d773d19`) still has the old gpt-4.1-mini code path; next image rebuild from main picks this up. Local/Mac answering uses the new model immediately.
- Content middle-band is now FULLY AUTOMATIC (operator decision 2026-12-30): `agent_read_reviews_f106.py --auto` sends each 100-999-word text to muse-ember-1.1 (OpenCode Go, via `nse_rag.answer._default_llm`), strict-JSON keep/drop+reason, recorded with model=`muse-ember-1.1`; malformed/failure -> row stays content_review (fail-closed, unchunked, never human). Orchestrator runs --auto by default (manual decisions file applied first if present). Live-verified on a scratch manifest: readable dividend text -> content_keep, garbled-font text -> content_drop, both with reasons. No user or Codex intervention in the loop. Tests: 8 passed in test_f106_scripts.py.
- Deploy note (repeated for visibility): EC2 demo image `nse-rag:d773d19` still runs the pre-switch code (gpt-4.1-mini answers, no auto middle-band stage). Next image rebuild from main picks up muse-ember-1.1 answers + --auto stage together. Local/Mac pipeline already uses both.
- Script-order fix (operator question 2026-12-30): EC2 spin-up moved AFTER local chunk/embed. `f106_2_upload_week.sh` now runs the local pipeline first (no --aws-url), then calls `f106_1_spin_up.sh`, then re-runs with --aws-url (stages skip, upload+verify only). No cloud cost during the long local crawl; tutorial amended.

## 2026-12-30 — Demo for week 2026-12-07..13 accepted by operator

- Operator ran the /ui demo for the Dec-7 week and said it works well. Acceptance recorded by operator statement (no file-by-eye review by user, per standing rule).
- Manual queue UI shown locally at `http://127.0.0.1:8000/man-job-queue` (tmux `manqueue`, caffeinated): 43 pending of 236 total (31 html_bad_encoding, 9 HTTP 404, 1 html_thin_content, 2 size_out_of_bounds); 193 completed. Pending items are download-block agent work, not user review.

## 2026-12-30 — Old prod app and data removed from EC2 (operator decision)

- Operator: remove old prod completely, free space. Removed container `nse-rag` (Chroma/F001 app, image `nse-rag:b96a93c`), pruned all unused Docker images (kept only demo image `d773d19` + `qdrant/qdrant:v1.21.0`), deleted old data `/mnt/nse-rag-data/work` (3.5 GB), removed its fstab line, detached and **deleted EBS volume `vol-0974af37315b240ea` (12 GB)**.
- Verified after: RAM used 1.8 GiB -> 875 MiB; root disk 95% -> 48% (4.6 GB free); demo healthy, Qdrant `f104_chunks_768` = 20,866 points green; public `/ui` 200. Caddy had zero routes to prod :8000, so nothing broke.
- Note: if Terraform state still lists the deleted 12 GB volume, the next `terraform plan` will show it missing — review plan before any apply; do not blindly recreate.

## 2026-12-31 — PAIL embed failures were Mac system proxy, not PAIL (fixed)

- Symptom: rerun of Nov 15-30 week failed at CRISIL lane `verify_embedder_space` (pail embed RuntimeError) even with PAIL machine up.
- Evidence: curl and http.client to PAIL MCP returned 200; httpx default failed `RemoteProtocolError`. `getproxies()` = 127.0.0.1:8000 (GreenTunn); `httpx.Client(trust_env=False)` worked. paild :8090 healthy locally.
- Fix: `PailReg30Classifier._post` uses `trust_env=False` (direct Tailscale, bypass system proxy). Live embed probe OK; tests 25 passed. Detail also appended to `~/repo/pail/docs/pail-bugs.md`.

## 2026-12-31 — Queue retry scripts + ICRA PDF-at-landing-url fix + queue UI filters

- EC2 torn down (stopped, EBS kept) per operator, in parallel with this work.
- Root cause of 227 ICRA `html_bad_encoding` jobs: ICRA `GetRationalReportFilePdf` URLs serve PDF bytes directly, but downloader treated them as HTML landing pages and failed the encoding check. Fix in `download_queued.py`: PDF magic at landing URL -> finish as PDF (with identity check). Regression test added.
- `scripts/retry_download_queue_f106.py`: PENDING download_failed/http_blocked only, one by one, pace 3.75s (1.5x) + 10% jitter, browser headers + per-host cookie seeding, CRISIL excluded, truncated URLs (nseindia.in/-) skipped, tags normalized from current doc error first (retagged + any crisil jobs closed), success completes jobs, failure re-tags. Live smoke (limit 1): BSE QIP 404 recovered, job completed.
- `scripts/retry_embed_queue_f106.py`: probes PAIL first (exit 2 with clear message if down), runs chunk/embed over queued docs' filing span, completes jobs now indexed.
- Automation: `f106_2_upload_week.sh` Stage D runs both retries after upload (sequential by design - same SQLite manifest; SKIP_RETRIES=1 to skip), Stage E re-runs pipeline+upload for recovered docs, end-of-script prints queue stats + manual retry commands + page instructions. `ingest_range_f106.py queue stats` prints pending by category/source.
- Queue UI (`/man-job-queue`): default shows PENDING; filters for category, status, source (icra/nse/bse-qip/crisil... from doc_id prefix/URL host) and keyword search; pending-by-category counts on top; cards show category/source/doc_id. Live verified: source=icra&category=download_failed -> 227 of 309.
- Tests: 268 passed.

## 2027-01-01 — INT8 quantization made the default everywhere (operator-requested)

- Root cause found: F10.4 added `int8_quantization` defaulting to **False** (`dc4a2fc`); only one-off F10.4 scripts passed `True`. The main path `open_qdrant_indexes` never passed it, and `ensure_collection` applied quantization only at creation — so the default `nse_equity_chunks` collection was built unquantized while `f104_chunks_768` (built by the F10.4 script) had INT8.
- Fix: default flipped to `True` in `QdrantChunkStore.__init__`/`from_url`/`in_memory`, explicit `int8_quantization=True` in `open_qdrant_indexes`, and `ensure_collection` now heals an existing unquantized collection via `update_collection` with `VectorParamsDiff` (probe-verified on the real server; the plain `quantization_config=` form silently no-ops, and Qdrant local/in-memory mode returns False for updates).
- Local verified: legacy `nse_equity_chunks` (1536-dim, 37,299 pts) went `quant=None` → int8 (quantile 0.99), status green. Disk 384 → 437 MB right after (optimizer keeps old + new segments during the merge; not a shrink claim). `f104_chunks_768` already int8.
- Remote verified (operator-approved): home IP had changed (59.93.8.155 → 120.56.210.235), so SSH was blocked; Terraform plan showed exactly 1 change (SSH SG rule) and was applied. EC2 Qdrant has only `f104_chunks_768` (35,033 pts), already int8/green — heal call is a no-op there. Tunnel used: `ssh -L 16333:127.0.0.1:6333` (Qdrant port is loopback-only on EC2).
- Tests: `uv run pytest` 281 passed (incl. new `test_default_collection_uses_int8`). `ruff` not installed in this env (`Failed to spawn: ruff`), so lint not run.

## 2027-01-01 — INT8 disk-size measurement: it does NOT save disk (correction)

- Measured with two fresh twin collections on local Qdrant (same 35,033 points/payloads/sparse vectors built the same way, optimizer green): no-quantization total **260 MB** vs INT8 total **282 MB**; dense vector storage 104 MB vs 127 MB. So INT8 as configured (`always_ram=False`, on_disk) costs **+8.5% total disk (+22% on dense storage) — 0% saved**. Reason: Qdrant keeps the original FP32 vectors (for exact rescoring) and stores the INT8 codes beside them; extra ≈ 23 MB ≈ 768 B/pt, as expected.
- The often-quoted 75% saving (FP32 3072 B/pt → INT8 768 B/pt) would need the originals discarded, which Qdrant scalar quantization does not do. Dense storage is only ~40% of the 260 MB twin (text payload + sparse BM25 + indexes are the rest), so even that hypothetical caps total saving near 30%. Real disk levers remain: text out of Qdrant (see zstd discussion), or dropping quantization if disk matters more than quantized-scan speed/RAM.
- The default-on code change above stands (operator-requested; matches F10.4 benchmark where INT8 retrieval was within noise), but it must not be justified as a disk saving.
- Remote deploy completed with the new code: image `nse-rag:80165c1` built on **PAIL** (amd64, native Docker Desktop via SSH; empty `--config` dir dodges the broken credential helper under SSH; ECR auth written as a token file since `docker login` cannot save credentials in an SSH session; tokens deleted after). ECR tags are immutable — the arm64 `:f63c73e` push from this Mac burned that tag, hence `:80165c1`. EC2 demo container restarted on `80165c1`; verified: `/health` ok (35,033 points, `f104_chunks_768`), collection config int8/green, live `/api/query` returned a cited answer (Mastek demo question). `f106_1_spin_up.sh` now pins `80165c1`.
- AGENTS.md: PAIL is now the recorded place for building Docker images (amd64); never build amd64 on this Mac.
