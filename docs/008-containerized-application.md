# F008 — Containerized Application — Journal

Implementation history/decisions/evidence. Task status lives only in the TODO.

## 2026-12-18 — Autopilot preflight + planning (F07.2 only)
- Scope `--only=F07.2` (F008). Preflight: `main` clean+green at `bcccdfa` (F007 merged, PR #4); 43 tests pass locally; instance `i-034bd6ce22c286f83` RUNNING (x86_64, Docker absent, EBS index 707M at `/mnt/nse-rag-data/work/nse-rag/data/index`, no on-instance `.env`).
- Blockers/evidence: operator `nse_rag_user` lacks ECR perms (`ecr:DescribeRepositories` AccessDenied) → Terraform ECR apply likely denied; stop-and-report per plan A008. A003 public-exposure = ESCALATE (default recommendation: SSH-tunnel-only private bind, no SG change).
- Branch `feat/containerized` cut; `.current` → F008 (local). No code/infra changes yet; awaiting explicit plan approval.

## 2026-12-18 — Plan approved; A003 = private SSH tunnel; volume shrink rejected
- Operator approved plan with A003 option 1 (private 127.0.0.1 bind + SSH tunnel, no SG change).
- 12->8 GiB data-volume shrink raised then explicitly dropped by operator: keep 12 GiB. Evidence: AWS CLI `modify-volume --help` states target size must be >= existing size, so shrink would need new-volume migration; not pursued.
- Implementation begins: FastAPI/uvicorn deps added (`uv add`), API/UI/container next. Terraform apply/EC2 changes remain separate gates.

## 2026-12-18 — Terraform ECR applied; local image build bug found/fixed
- Apply (operator-approved, fresh plan): 2 added/0/0 — `aws_ecr_repository.app` (`nse-rag`, IMMUTABLE, scan-on-push) + inline `nse-rag-f008-ecr-pull` on existing role. Verified via `iam get-role-policy` (GetAuthorizationToken on `*` as AWS requires; pull actions only on repo ARN) and scoped `ecr describe-repositories`. Operator create rights existed despite earlier unscoped DescribeRepositories denial.
- Local amd64 image built (261 MB, amd64/linux; no `.env`/PDFs inside) but startup crashed: entrypoint `execvp("uvicorn")` ENOENT. Root cause: venv console-script shebang `#!/app/.venv/bin/python` (builder path) vs runtime venv copied to `/opt/venv`. Fixed per plan A011 (venv at `/app/.venv`, `python -m uvicorn`, pinned entrypoint python). Rebuild+smoke pending.
- Real-index API smoke (host, TestClient): `/health` ok node_count=36853, UI 200.
