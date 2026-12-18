# F007 — AWS Infrastructure & Linux Validation — TODO

Canonical task/status source. Branch: `feat/aws-infra` (cut from main d7b514b).

- [x] T001 Resolve A006 (dedicated keypair) and A007 (operator override: SSH open 0.0.0.0/0, contradicts R001 — see plan A002)
- [x] T002 Write Terraform config (P001.1–P001.3) + tfvars.example + .gitignore additions
- [x] T003 `terraform fmt -check -diff`, `init`, `validate` — record evidence (provider v6 removed aws_volume_attachment.delete_on_termination; dropped)
- [x] T004 `terraform plan` — 5 to add/0/0; AMI ami-07a348a62693d5f3f noble amd64 confirmed. AWAITING operator review/approval to apply
- [ ] T005 Apply — ONLY after separate explicit operator approval of reviewed plan
- [ ] T006 SSH smoke: SG allows 22 from admin_cidr only; no other ingress; mount + df evidence
- [ ] T007 Rsync repo + data/ to EBS mount (no secrets, no .venv); `uv sync --locked` on instance
- [ ] T008 `uv run pytest -q` on instance — record separately from local/CI results
- [ ] T009 Chroma/BM25 node-ID parity on existing index (no re-ingest)
- [ ] T010 Representative queries dense/hybrid/hybrid-rerank (A009 credential gate)
- [ ] T011 Journal evidence, state-backup note, follow-ups for F07.2 (443/HTTPS, ECR role, EIP?)
- [ ] T012 Converge: lint/tests per AGENTS.md exact commands; commit per completed TODO; push

Phase gates: T005 blocked on T004 review + approval. T010 blocked on A009.
