# F10.5 Journal — AWS Qdrant Deployment & F10.4 Data Push

## 2026-12-29 — Start + preflight
- Spec `docs/feat/F10.5-aws-qdrant-deploy.md` FINAL; A001–A006 resolved
  (t3.medium reuse, 8 GiB gp3 at /qdrant/storage, snapshot transfer,
  private Qdrant, OpenCode key to Secrets Manager, stop-after-verify).
- Branch `feat/f10.5-aws-qdrant` from main `75f3c89`. Pre-existing dirt
  (eval logs/json) left untouched/unstaged per approval digest.
- Existing infra (Terraform state, `infra/terraform`): single EC2
  (var-driven type, default t3.small; tfvars gitignored), 12 GiB gp3
  data volume at /mnt/nse-rag-data, EIP, SG ssh+443+80, IAM role
  nse-rag/* Secrets read + ECR pull, secrets as empty containers
  seeded out-of-band. EC2 compose already defines qdrant v1.21.0
  loopback-only (named volume) + app (QDRANT_COLLECTION env).
- Version check: local Qdrant container reports 1.21.0 == compose
  image qdrant/qdrant:v1.21.0 → snapshot route compatible (A003).
- AWS MCP tools returned "unsupported call" in this env; live state
  evidence will come from `terraform plan` (drift) instead.
- Next: T002 Terraform changes + plan → STOP for apply approval.
- PAIL not needed for F10.5 (docs already embedded in F10.4; EC2
  queries use OpenCode). Operator asked to shut it down: Windows
  service `paild` on `ssh pail` stopped 2026-12-29; `llama-swap`
  processes gone; MCP endpoint returns 502. Restart when needed:
  `Start-Service paild` on the pail machine (or ask agent via ssh).
  Separate `unlimited-ocr-2` python servers left running (not PAIL).

## 2026-12-29 — T002 Terraform plan (awaiting apply approval)
- Changes: `instance_type` default + local tfvars → t3.medium;
  `aws_ebs_volume.qdrant` 8 GiB gp3 encrypted + attachment /dev/sdf;
  S3 bucket `nse-rag-f105-qdrant-backups-<account>` (versioning, SSE
  AES256, public-access block) + EC2 read-only policy (List/Get);
  secret `nse-rag/opencode-api-key` added to secret_names.
- `terraform fmt` + `validate` clean. Plan saved (/tmp/f105.tfplan,
  text in `eval/f10.5-terraform-plan.txt`): **8 to add, 1 to change,
  0 to destroy**. Live instance `i-0b93de5a61326db4b` t3.small in
  state; in-place type change only (brief stop/start at apply);
  EIP 15.207.74.20, IAM, SG, root + data volumes untouched. No drift.
- STOPPED at apply gate (project rule): awaiting explicit approval.
- Apply #1 died with its shell session mid instance-modify (lesson:
  run applies in tmux). Re-plan 2 add/1 change, apply in tmux:
  instance became t3.medium running, EIP unchanged. Attachment then
  failed: /dev/sdf already used by F007 data volume. Fixed to
  /dev/sdg, re-plan 1 add, apply complete. Volume vol-00237239f516596a7
  (8 GiB gp3) attached at /dev/sdg.
- OpenCode secret seeded to Secrets Manager (version 7356...; value
  from env, never printed/committed).
- BLOCKER: SSH timeout. SG allows only 59.93.146.172/32; current
  operator public IP is 120.56.211.237. Awaiting operator decision:
  reconnect on old network, or approve SG cidr update via Terraform.
- SSH unblocked via operator-approved option 2: tfvars ssh_ingress_cidr
  59.93.146.172/32 → 120.56.211.237/32 (IP verified identical by two
  check services before plan, rechecked before apply; plan 1 change,
  applied clean). Note: operator IP is not permanent — recheck before
  each future SSH session; update the same var if it moves again.
- T004 done: /dev/nvme2n1 formatted ext4 (blank confirmed), mounted
  /qdrant/storage, fstab UUID entry added. Docker: existing app
  container nse-rag (ECR b96a93c, loopback 8000) + Caddy 443 left
  untouched; no Qdrant was running. Started nse-qdrant-f105
  (qdrant/qdrant:v1.21.0, bind /qdrant/storage, 127.0.0.1:6333,
  restart unless-stopped) — version 1.21.0 verified live.
- Operator change: Qdrant EBS 8 → 40 GiB permanent in Terraform
  (plan 1 change in-place, applied; resize2fs online; df shows 40G).
  Spec A002/DoD updated (~3M-point capacity at ~12 KB/pt).
- Operator clarification on A006: "kill" = stop instance ONLY;
  EBS volumes (incl. 40 GiB Qdrant) stay attached with data — next
  start needs no re-upload/restore. Spec §6/A006 updated.
- T005 transfer done: local snapshot `f104_chunks_768-3044...snapshot`
  148,570,112 bytes, sha256 d11a4742... uploaded to S3 bucket
  (exact size listed); S3 copy downloaded back to Mac for integrity
  check — sha256 identical. Restored on EC2 Qdrant 1.21.0 via
  snapshots/recover (file had to be placed in container
  /qdrant/snapshots). Verified on EC2: status green, **12,208 points,
  518 distinct doc_ids (scroll count), dense 768 cosine on_disk,
  INT8 quantile 0.99 always_ram=false, legacy_circular_id points=0**,
  payload sample has source_url + real page_number (449) + text.
  Note: S3 presigned-URL download to EC2 failed silently; identical
  file went over SSH instead (same sha256) — S3 copy itself verified.
- API gap found + operator decision "768 permanently": EMBEDDING_DIM
  constant 1536 -> 768; RemoteEmbedder learns server-side
  `dimensions` from EMBEDDING_DIMENSIONS env; load_secrets maps
  nse-rag/opencode-api-key -> EMBEDDING_API_KEY (optional secret).
  Tests updated (test_embeddings explicit 1536, tier1 space-check
  768). Full suite: 242 passed. Ruff: 20 pre-existing notes on
  touched files, none on new lines. F09.2 incremental-build probe
  still expects 1536 for the old F001 collection (separate path).

## T006/T007 final (2026-12-29)
- Operator direction: AWS app needs **no Chroma and no PDF parsing** (only
  chunks/vectors served). Surgery commit `007e5e4`: Qdrant-only
  index_store/cli/api (Chroma builders removed), PyMuPDF import made lazy
  in ingest and pruned from the Docker runtime stage, `source_url`
  citations via doc_id/filing_date fallbacks in answer/api. Chroma deps
  removed from pyproject (uv.lock −944 lines). Tests rewritten to Qdrant
  (index_store/ingest_inc/retrieval/cli/compatibility); suite 241→243 passed
  (new UA + source_url regression tests).
- Image built on **PAIL** (native amd64) per operator: `nse-rag:007e5e4`
  (ECR 225,094,461 B), pulled on EC2 (ECR login token piped from Mac; no
  aws cli on EC2). Verified in-container: api imports OK, `pymupdf` and
  `chromadb` both absent. PAIL SSH build troubles logged to
  `~/repo/pail/docs/pail-bugs.md` (credential-helper/logon-session,
  no ECR push creds on PAIL → save/scp/load/push path).
- **Live-query bug found:** every query 500'd after ~15 s. Root cause:
  OpenCode behind Cloudflare returns 403/error 1010 for urllib's default
  User-Agent; the curl fallback cannot run in the slim image (no curl).
  Fix commit `1897a0c`: send `User-Agent: curl/8.7.1` in RemoteEmbedder.
  Reproduced identically from Mac; AWS secret key verified valid
  (HTTP 200, 768d vector) once UA is set. Local `.env` key (43 chars)
  returns 401 Invalid credential — stale, refresh before next local use.
- Rebuilt on PAIL as `1897a0c` (ECR 218,929,480 B), pulled on EC2,
  disposable test container (Qdrant netns, loopback 18000) recreated.
  Test-key sha mismatch worked around with a fresh throwaway key+hash
  injected only into the test container (prod secret untouched); test
  container + keys deleted afterwards.
- **Live verification:** `/health` backend=qdrant, 12,208 pts,
  collection f104_chunks_768. Unauth → 401. Five hard questions (dense
  top-5): **4/5 exact hit@5** with page + source_url citations; CARE
  IL&FS gold missed but top hit = same company, sibling release
  (near-duplicate). Latency 7.7–21.2 s incl. LLM answer. Filter test
  doc_type=credit_rating → crisil hit. Idle: Qdrant 39.7 MiB, app 229 MiB.
- **Reboot/persistence test passed:** stop → start instance; Qdrant
  auto-started from the 40 GiB `/qdrant/storage` volume, points_count
  still 12,208, **no re-upload** (A006 proof).
- Audit written: `eval/f10.5-aws-audit.{md,json}`. Prod `nse-rag`
  container + Caddy untouched throughout (public cut-over is later work).
  Instance stopped after verification (volumes stay attached).

## T008 UI demo plan added (2026-12-29)
- Operator asked for a browser UI demo and branch reopen. F08.3
  (`docs/012-web-interface-*`) already built the UI: `infra/ec2/ui.html`
  (template-02 theme, Caddy `/ui` handle, demoed 2026-12-21 against the
  old prod Chroma app). T008 reuses it unchanged: demo app container
  from `1897a0c` on loopback :18001 + docker network to Qdrant, Caddy
  proxy target temporarily swapped 8000→18001 (backup/restore), prod
  container untouched. Detail in plan T008.
## Correction (2026-12-29, key source)
- Earlier note "local .env key invalid/stale" was wrong. `.env`
  EMBEDDING_API_KEY (43 chars) is the **local embedding server** key
  (`EMBEDDING_BASE_URL=http://192.168.1.39:8889/v1`, model `default`) —
  never an OpenCode key; OpenCode 401 for it is expected.
- AWS secret `nse-rag/opencode-api-key` (created 2026-12-29 10:24 IST)
  was seeded from the **shell environment variable `OPENCODE_API_KEY`**
  (51 chars, matches secret length; journal T003: "value from env").
  No OpenCode key exists in `.env`. Audit files corrected accordingly.
- T008 acceptance pinned by operator (2026-12-29): agent HTTPS checks are
  NOT sufficient. Operator must run the demo manually in a real browser
  and tell the agent they are happy. Instance stays running until then;
  no teardown/merge/stop before operator acceptance.
- T008 setup done (2026-12-29), awaiting operator manual demo:
  instance started (operator IP unchanged); `f105net` created, Qdrant
  connected (no recreate); demo app `nse-rag-f105demo` (image 1897a0c,
  loopback 127.0.0.1:18001, normal entrypoint/secrets) healthy —
  /health f104_chunks_768/12,208. In-container diag (embed via OpenCode
  + dense search) top hit = gold crisil:2204494 page 1 + source_url.
  Caddyfile backed up to `/etc/caddy/Caddyfile.f105demo-backup`, proxy
  8000→18001, `caddy validate` OK, restarted. External HTTPS: /ui 200
  (md5 == repo ui.html), /health = demo app, unauth query 401. Prod
  container untouched. Instance LEFT RUNNING for operator acceptance.
- T008 demo bug (operator screenshot): citation cards showed doc id +
  page but NO source URL. Root cause: F08.3 ui.html predates the API
  `source_url` field (F10.5) and never rendered it. Fix: ui.html now
  renders `entry.source_url` as a safe link (createElement/textContent,
  http/https scheme check only, target=_blank rel=noopener), regression
  test in test_web_ui.py (8 passed). Deployed to EC2 /var/www/nse-rag/
  (served md5 == repo). Instance still running for operator re-demo.
- T008 ACCEPTED by operator (2026-12-29): manual browser demo at /ui,
  "beautiful. we happy." after the source_url link fix. Teardown done:
  Caddyfile backup restored (proxy back to 127.0.0.1:8000, validated,
  /health = prod 36,853 nodes), demo container + f105net removed,
  Qdrant still 12,208 pts, prod untouched. Instance stopped (A006);
  volumes stay attached. Branch merged to main.
