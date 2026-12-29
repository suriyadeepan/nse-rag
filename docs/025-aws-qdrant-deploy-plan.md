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
