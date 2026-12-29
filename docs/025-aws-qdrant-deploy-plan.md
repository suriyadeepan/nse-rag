# F10.5 Plan — AWS Qdrant Deployment

Branch: `feat/f10.5-aws-qdrant` from main `75f3c89`.

## Steps
T001 Preflight (done partly): Terraform state = existing EC2 in
 `infra/terraform`; instance_type var governs size; existing 12 GiB
 gp3 data volume at `/mnt/nse-rag-data`; compose already has private
 Qdrant v1.21.0 (loopback 6333, named volume). Live-state check via
 terraform plan drift (AWS MCP unsupported in this env; plan is the
 recorded evidence). Copy-proof: nothing applied before plan review.
T002 Terraform changes (no apply): instance_type default `t3.medium`
 (+ local tfvars), new `aws_ebs_volume.qdrant` 40 GiB gp3 encrypted +
 `aws_volume_attachment` at `/dev/sdf`, S3 backup bucket (private,
 SSE, public-access block, versioning) + EC2 role read-only policy
 on that bucket, add `nse-rag/opencode-api-key` to secret_names.
 `terraform fmt/validate`, then `terraform plan` saved to
 `eval/f10.5-terraform-plan.txt`. STOP for apply approval.
T003 After approval: EBS snapshot of root + data volumes first;
 seed OpenCode secret value out-of-band (operator env → Secrets
 Manager, never in code/state); `terraform apply`; instance resizes
 (stop/start by Terraform), EIP/IAM/SG unchanged.
T004 OS mount (SSH): format-if-blank the new volume, mount at
 `/qdrant/storage`, add fstab entry (by UUID) so it survives reboot;
 verify `findmnt`, `df -h`.
T005 Qdrant up: EC2 compose override binds host `/qdrant/storage`
 to container `/qdrant/storage`, loopback 6333 only. Start qdrant
 service only (not full app yet). Create snapshot of local
 `f104_chunks_768`, upload to S3 bucket, restore on EC2 Qdrant;
 verify exactly 12,208 points, 518 docs, dims/quantization/payloads,
 zero `legacy_circular_id`; keep a second S3 copy as backup.
T006 API verification: run app against Qdrant with
 `QDRANT_COLLECTION=f104_chunks_768` (test config; existing F001
 store untouched), seeded OpenCode key for query embedding.
 Representative queries all tiers, filters, citations to original
 URLs, HTTPS/Bearer check. Compare vs local benchmark
 (R@1 0.60/R@5 0.75/R@10 0.85/MRR 0.6777), record RAM/disk/CPU/latency.
 Reboot test: Qdrant starts and data intact, then restore normal
 app config state.
T007 Finish: audit report `eval/f10.5-aws-audit.md/.json`, journal,
 tests (`IS_TESTING=1 uv run pytest -q`), ruff on touched files.
 Stop instance (A006). Merge only after live verification passes.

## Rollback
Snapshot-restore EBS volumes; Terraform: instance_type back to
`t3.small`, detach/delete qdrant volume only after data copied out,
remove S3 bucket policy additions; secret can stay (harmless).

## T008 UI demo (added 2026-12-29, operator request — branch reopened)
Goal: operator sees the F10.5 Qdrant app working in a real browser at the
existing demo UI, **without cutting over prod**.

Reuse from F08.3 (`docs/012-web-interface-*`, already built + demoed):
- `infra/ec2/ui.html` as-is (template-02 theme; masked in-memory token,
  Bearer-only same-origin calls, safe text-only rendering; tests in
  `tests/test_web_ui.py`). No UI redesign, no new frontend code.
- Existing Caddy `/ui` static handle (serves `/var/www/nse-rag/ui.html`)
  and HTTPS/IP-cert setup on EC2 — unchanged except proxy target below.

Steps:
1. Start instance (recheck operator IP + SG first, per T003 note);
   verify prod `nse-rag` (Chroma/F001, :8000) + Caddy + Qdrant healthy.
2. Connect `nse-qdrant-f105` to a new docker network `f105net`
   (`docker network connect`, no recreate, loopback 6333 publish kept).
3. Run demo app from image `nse-rag:1897a0c` on `f105net`, published
   **loopback only** `127.0.0.1:18001:8000`, env
   `QDRANT_URL=http://nse-qdrant-f105:6333`,
   `QDRANT_COLLECTION=f104_chunks_768`, `EMBEDDING_DIMENSIONS=768`,
   normal entrypoint (Secrets Manager keys + prod API-key sha, so the
   operator's existing UI token works; no new token, nothing printed).
4. Back up live Caddyfile on EC2; change only the `reverse_proxy`
   target `127.0.0.1:8000` → `127.0.0.1:18001`; `caddy validate`,
   restart caddy. `/ui` page file itself unchanged (md5 check).
5. Verify over HTTPS: `/ui` 200 without token, `/health` shows
   `f104_chunks_768`/12,208, unauth query 401, valid-token dense query
   through `/ui`'s path returns refs with `source_url`; :8000/:18001
   unreachable externally; Caddy log free of Authorization.
6. **Operator headed-browser demo** at `https://15.207.74.20/ui`
   (same gate as F08.3 T006). Report bugs as regression tests if any.
7. **Acceptance (operator gate):** the demo is NOT accepted by agent
   checks alone. The instance stays RUNNING after step 5 so the operator
   can open `https://15.207.74.20/ui` and run the demo manually in a real
   browser. T008 passes only when the operator personally tries it and
   tells the agent they are happy. Until then: no teardown, no merge,
   no instance stop (A006 stop is deferred by this gate).
8. Teardown demo (only after operator acceptance in step 7): restore
   Caddyfile backup + restart caddy, remove demo app container +
   `f105net` (prod container untouched throughout), stop instance
   (A006) unless operator approves permanent cut-over (separate
   decision; cut-over would repoint proxy or replace prod container
   with `1897a0c` on :8000).

Acceptance criteria for T008: (a) agent HTTPS checks in step 5 pass;
(b) operator manually runs the browser demo at `/ui` against the new
Qdrant app; (c) operator tells the agent they are happy. All three
required; (c) is the final gate — agent must not declare T008 done,
teardown, merge, or stop the instance before it.
