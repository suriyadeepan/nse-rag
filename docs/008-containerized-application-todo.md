# F07.2 — Containerized Application — TODO (canonical status)

- [x] T001 Plan approval (A003 = private SSH tunnel) — approved by operator
- [x] T002 FastAPI service + UI + unit tests (P001); 48 passed
- [ ] T003 Dockerfile/.dockerignore; local amd64 build + run + smoke (P002, A005/A007 experiments) — uvicorn shebang bug found+fixed (A011), rebuilding
- [x] T004 Terraform ECR + inline ECR-pull policy applied (2 add/0/0, verified live via get-role-policy + scoped describe)
- [ ] T005 Push image to ECR (manual, SHA tag); EC2: install Docker, pull via role, run container, verify health + 3 modes + no-ingest + secrets absent from image/logs
- [ ] T006 Journal + README/runbook update; converge; headed demo; merge
