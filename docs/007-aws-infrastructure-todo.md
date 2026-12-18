# F007 — AWS Infrastructure & Linux Validation — TODO

Canonical task/status source. Branch: `feat/aws-infra` (cut from main d7b514b).

- [x] T001 Resolve A006 (dedicated keypair) and A007 (operator override: SSH open 0.0.0.0/0, contradicts R001 — see plan A002)
- [x] T002 Write Terraform config (P001.1–P001.3) + tfvars.example + .gitignore additions
- [x] T003 `terraform fmt -check -diff`, `init`, `validate` — record evidence (provider v6 removed aws_volume_attachment.delete_on_termination; dropped)
- [x] T004 `terraform plan` — 5 to add/0/0; AMI ami-07a348a62693d5f3f noble amd64 confirmed. AWAITING operator review/approval to apply
- [x] T005 Apply — operator approved; 5 added. Follow-up user_data fix: APPLIED 2026-12-18 via Secrets Manager plan (instance restarted, cloud-init done, EBS mount persisted — see journal)
- [x] T006 SSH smoke: SG = tcp/22 0.0.0.0/0 only (operator override); SSH OK x86_64 Ubuntu 24.04.5; mount bug (NVMe) fixed live + TF fix applied; mount persistence across restart PROVEN 2026-12-18
- [x] T007 Rsync repo + data/ to EBS (3.0 GB; NOTE .env inadvertently included, unused — see journal); uv sync --locked OK after apt build-essential (pystemmer/cc)
- [x] T008 `IS_TESTING=1 uv run pytest -q` on instance — 35 passed, 10.83s (separate from local/CI)
- [x] T009 Parity: chroma=36853 bm25=36853 PARITY_OK=True (no re-ingest)
- [x] T010 Representative queries dense/hybrid/hybrid-rerank VERIFIED on-instance via Secrets Manager loader 2026-12-18 (all EXIT=0; first attempts blocked only by OpenAI no-credits, succeeded after operator top-up; inadvertent on-instance `.env` NOT used — see journal)
- [x] T011 Journal evidence complete incl. state-backup note + F07.2 follow-ups (443/HTTPS, ECR role, EIP, uv PATH) — see converge close-out entry in journal
- [x] T012 Converge 2026-12-18: CONVERGED (see journal close-out: pytest 43 passed, TF fmt/validate/plan clean/no-changes, ruff unavailable pre-existing, lineage R001–R006 traced); committed + pushed per task
- [x] T013 R006/A011 Terraform COMPLETE 2026-12-18: inline `aws_iam_role_policy.secrets_read` (managed-policy design abandoned — operator lacks `iam:CreatePolicy`; `list-role-policies` gate authorized, plan exactly 1 add/0/0, apply OK). Final plan: no changes. Secrets+role+profile+instance from prior partial apply all in state
- [x] T014 EC2 startup loader `infra/ec2/load_secrets.py` (stdlib SigV4 + IMDSv2, `--check-only`, values env-only) + `tests/test_load_secrets.py` — 8 passed locally; live X-Amz-Target bug found+fixed; on-instance fetch VERIFIED OK after inline policy (T013/T015)
- [x] T015 Seeding + loader check + T010 queries DONE 2026-12-18 (values put from local `.env` on operator machine only; `--check-only` OK/OK; T010 verified). Inadvertent on-instance `.env` DELETED 2026-12-18 at operator direction (local `.env` untouched; post-delete loader check still OK)

Phase gates: T013 policy blocker resolved via inline role policy (2026-12-18). T010 verified. Access Analyzer `validate-policy` denied for operator user (see journal) — IAM scope verified from applied policy document instead.
