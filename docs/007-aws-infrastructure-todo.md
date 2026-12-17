# F007 — AWS Infrastructure & Linux Validation — TODO

Canonical task/status source. Branch: `feat/aws-infra` (cut from main d7b514b).

- [ ] T001 Resolve A006 (SSH keypair choice) and A007 (admin_cidr /32 confirm)
- [ ] T002 Write Terraform config (P001.1–P001.3) + tfvars.example + .gitignore additions
- [ ] T003 `terraform fmt -check -diff`, `init`, `validate` — record evidence
- [ ] T004 `terraform plan` — operator review (A005 AMI/arch confirmed from plan output)
- [ ] T005 Apply — ONLY after separate explicit operator approval of reviewed plan
- [ ] T006 SSH smoke: SG allows 22 from admin_cidr only; no other ingress; mount + df evidence
- [ ] T007 Rsync repo + data/ to EBS mount (no secrets, no .venv); `uv sync --locked` on instance
- [ ] T008 `uv run pytest -q` on instance — record separately from local/CI results
- [ ] T009 Chroma/BM25 node-ID parity on existing index (no re-ingest)
- [ ] T010 Representative queries dense/hybrid/hybrid-rerank (A009 credential gate)
- [ ] T011 Journal evidence, state-backup note, follow-ups for F07.2 (443/HTTPS, ECR role, EIP?)
- [ ] T012 Converge: lint/tests per AGENTS.md exact commands; commit per completed TODO; push

Phase gates: T005 blocked on T004 review + approval. T010 blocked on A009.
