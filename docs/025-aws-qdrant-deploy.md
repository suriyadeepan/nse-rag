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
