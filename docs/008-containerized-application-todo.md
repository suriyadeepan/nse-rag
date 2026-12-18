# F008 — Containerized Application — TODO (canonical status)

- [ ] T001 Plan approval (incl. A003 exposure ESCALATE) — GATE
- [ ] T002 FastAPI service + UI + unit tests (P001); `uv run pytest -q` green
- [ ] T003 Dockerfile/.dockerignore; local amd64 build + run + smoke (P002, A005/A007 experiments)
- [ ] T004 Terraform ECR + inline ECR-pull policy; fmt/validate/plan reviewed — apply GATE (separate approval)
- [ ] T005 Push image to ECR (manual, SHA tag); EC2: install Docker, pull via role, run container, verify health + 3 modes + no-ingest + secrets absent from image/logs
- [ ] T006 Journal + README/runbook update; converge; headed demo; merge
