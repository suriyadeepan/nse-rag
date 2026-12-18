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
- [ ] T010 Representative queries dense/hybrid/hybrid-rerank — NOW via Secrets Manager loader (A011/R006); blocked on approved apply (T013) + out-of-band seeding (T015). The inadvertent on-instance `.env` must NOT be used.
- [ ] T011 Journal evidence, state-backup note, follow-ups for F07.2 (443/HTTPS, ECR role, EIP?)
- [ ] T012 Converge: lint/tests per AGENTS.md exact commands; commit per completed TODO; push
- [ ] T013 R006/A011 Terraform: PARTIAL APPLY 2026-12-18 — secrets (imported after interrupted apply), role, profile, instance (profile + NVMe user_data) applied/in-state. BLOCKED: `aws_iam_policy.secrets_read` denied (`iam:CreatePolicy` not authorized for operator) → remaining plan 2 to add (policy + attachment), 0/0. Needs permission grant or admin-created policy, then re-apply
- [x] T014 EC2 startup loader `infra/ec2/load_secrets.py` (stdlib SigV4 + IMDSv2, `--check-only`, values env-only) + `tests/test_load_secrets.py` — 8 passed locally; live fetch unverified until T015
- [ ] T015 Seeding DONE 2026-12-18 (both values put from local `.env` on operator machine, never printed/copied to EC2). Pending: loader `--check-only` OK + T010 queries after T013 policy lands; operator-directed removal decision for pre-existing inadvertent `.env`

Phase gates: T005 blocked on T004 review + approval. T010/T015 blocked on approved T013 apply. Access Analyzer `validate-policy` denied for operator user (see journal) — IAM scope verified structurally from planned policy instead.
