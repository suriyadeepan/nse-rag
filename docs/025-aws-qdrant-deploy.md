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
