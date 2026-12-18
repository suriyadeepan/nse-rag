# F07.2 — Containerized Application — TODO (canonical status)

- [x] T001 Plan approval (A003 = private SSH tunnel) — approved by operator
- [x] T002 FastAPI service + UI + unit tests (P001); 48 passed
- [x] T003 Dockerfile/.dockerignore; local amd64+arm64 builds, run + smoke — shebang fix A011; RW mount (A007 experiment: ro impossible)
- [x] T004 Terraform ECR + inline ECR-pull policy applied (2 add/0/0, verified live via get-role-policy + scoped describe)
- [x] T005 Pushed `3e7feb9...` to ECR; EC2 Docker installed, pulled via role, container running 127.0.0.1:8000, health+UI+3 modes verified, no-ingest, no secrets in image/logs
- [ ] T006 Journal + README/runbook updated; headed demo done by operator (mode variance = proven CLI/LLM nondeterminism, journaled; UI duplication fixed+redeployed); converge; merge
