# F07.2 — Containerized Application — Journal

Implementation history/decisions/evidence. Task status lives only in the TODO.

## 2026-12-18 — Autopilot preflight + planning (F07.2 only)
- Scope `--only=F07.2` . Preflight: `main` clean+green at `bcccdfa` (F007 merged, PR #4); 43 tests pass locally; instance `i-034bd6ce22c286f83` RUNNING (x86_64, Docker absent, EBS index 707M at `/mnt/nse-rag-data/work/nse-rag/data/index`, no on-instance `.env`).
- Blockers/evidence: operator `nse_rag_user` lacks ECR perms (`ecr:DescribeRepositories` AccessDenied) → Terraform ECR apply likely denied; stop-and-report per plan A008. A003 public-exposure = ESCALATE (default recommendation: SSH-tunnel-only private bind, no SG change).
- Branch `feat/containerized` cut; `.current` → F07.2 (local). No code/infra changes yet; awaiting explicit plan approval.

## 2026-12-18 — Plan approved; A003 = private SSH tunnel; volume shrink rejected
- Operator approved plan with A003 option 1 (private 127.0.0.1 bind + SSH tunnel, no SG change).
- 12->8 GiB data-volume shrink raised then explicitly dropped by operator: keep 12 GiB. Evidence: AWS CLI `modify-volume --help` states target size must be >= existing size, so shrink would need new-volume migration; not pursued.
- Implementation begins: FastAPI/uvicorn deps added (`uv add`), API/UI/container next. Terraform apply/EC2 changes remain separate gates.

## 2026-12-18 — Terraform ECR applied; local image build bug found/fixed
- Apply (operator-approved, fresh plan): 2 added/0/0 — `aws_ecr_repository.app` (`nse-rag`, IMMUTABLE, scan-on-push) + inline `nse-rag-f008-ecr-pull` on existing role. Verified via `iam get-role-policy` (GetAuthorizationToken on `*` as AWS requires; pull actions only on repo ARN) and scoped `ecr describe-repositories`. Operator create rights existed despite earlier unscoped DescribeRepositories denial.
- Local amd64 image built (261 MB, amd64/linux; no `.env`/PDFs inside) but startup crashed: entrypoint `execvp("uvicorn")` ENOENT. Root cause: venv console-script shebang `#!/app/.venv/bin/python` (builder path) vs runtime venv copied to `/opt/venv`. Fixed per plan A011 (venv at `/app/.venv`, `python -m uvicorn`, pinned entrypoint python). Rebuild+smoke pending.
- Real-index API smoke (host, TestClient): `/health` ok node_count=36853, UI 200.

## 2026-12-18 — Read-only index mount fails (A007 experiment result)
- Container (amd64, emulated locally) started after A011 fix but `/health` = 503 `indexes unavailable: InternalError`.
- Host experiment (native): `open_local_indexes` on a chmod read-only copy of `data/index` raises `chromadb.errors.InternalError: attempt to write a readonly database` at `PersistentClient` — identical failure. Chroma SQLite opens RW.
- Decision: mount EBS index RW (app only reads: `open_local_indexes`+retrieve; never ingest at startup). README/plan updated; no image rebuild needed (runtime mount flag).

## 2026-12-18 — Local container verified; pushed to ECR; deployed on EC2 (renamed F07.2)
- Feature renamed F008 -> F07.2 everywhere (docs/code/TF; ECR repo tag Feature=F07.2 applied in-place, plan then clean). Commit `3e7feb9`.
- Local: amd64 image rebuilt after shebang fix; native arm64 smoke of identical Dockerfile: `/health` ok (36853), UI 200, hybrid query returned cited answer + Supported claims; image contains no `.env`/PDFs; no secret-like lines in logs.
- Host experiment proved read-only index mount impossible (Chroma `InternalError: attempt to write a readonly database`); RW mount adopted (app reads only).
- ECR: pushed `nse-rag:3e7feb9ee4cb1cdb1012874386dad940b196b225` (immutable), digest `sha256:22871577...`, 260,885,882 bytes. Operator login/push succeeded.
- EC2: apt `docker.io` only (`awscli` has no 24.04 apt candidate; used `uvx --from awscli` for ECR login via instance role — Login Succeeded, pull OK). Docker enabled on boot.
- BUG: container entrypoint IMDS token PUT timed out at hop limit 1. Fix: Terraform `http_put_response_hop_limit` 1->2, plan 1 in-place update/0 destroy, applied. Secrets then fetched inside container (A006 verified).
- BUG: index `InternalError` on EC2 despite RW mount — files ubuntu-owned (1000:1000), container ran as `app`. Fix: `--user 1000:1000` on `docker run`.
- Running: `--restart unless-stopped`, bound `127.0.0.1:8000` only (ss confirms), `/health` ok node_count=36853 on EC2 and via SSH tunnel from operator machine (`-L 18001:...`). All 3 modes POST 200 on EC2 (`dense` 4 refs, `hybrid` 4 refs/14 claims, `hybrid-rerank` 5 refs/12 claims, all sufficient-evidence=False path with Supported claims). Container logs: 0 secret-like lines.
- IAM validation: Terraform MCP/AWS MCP/Terraform skill/IAM Policy Validator still unavailable in session; policy validated by `iam get-role-policy` inspection + live least-privilege use (pull-only succeeded). Recorded as inspected-not-validator-passed.
## 2026-12-18 — Headed demo feedback: mode inconsistency investigated (not an API bug); UI duplication fixed
- Demo (operator): `NSE/CMTR/123` query — dense insufficient, hybrid proper answer, hybrid-rerank insufficient (with duplicated insufficient text in UI).
- Experiment 1 (CLI parity): CLI dense also insufficient; CLI hybrid-rerank succeeded once with correct [S1] (QVC Market Maker passage, Ref 123/2026).
- Experiment 2 (API probe, local): hybrid-rerank via API insufficient 2/2 runs, refs=[].
- Experiment 3 (isolate): direct `retrieve(hybrid-rerank)` returns correct passage #1 (score 0.326, circular 67520910efbdb148 p1); `answer_from_passages` on identical nodes x3 -> success, insufficient, insufficient. Root cause: answer LLM (gpt-4.1-mini) nondeterministically emits INSUFFICIENT_EVIDENCE — evidence shows "Circular Ref. No: 123/2026", not literal "NSE/CMTR/123". Dense failure is retrieval-side (exact-ID dense weakness documented F002).
- Conclusion: API faithfully preserves existing CLI pipeline behavior (spec R004/R006, no retrieval changes in scope). No API fix; nondeterminism recorded as known pipeline limit. Improvement (e.g. temperature=0) would change merged answer behavior — separate decision/feature.
- UI bug fixed: removed insufficient-evidence banner that duplicated the answer text (`src/nse_rag/api.py`), regression assertion in `tests/test_api.py::test_health_and_ui`.
- Operator demo follow-up: question on persons banned from dealing in securities (India Energy Exchange scrip) answered correctly in all 3 modes — supports content/nondeterminism explanation over systematic API failure.
## 2026-12-18 — Converge close-out (CONVERGED)
- Lineage traced R001-R006 -> A001-A014 -> T001-T006 -> code/tests/live deployment. All acceptance criteria verified with evidence above except IAM Policy Validator (unavailable/blocked in session; policy inspected live via get-role-policy + proven pull-only use).
- Final gates: `uv run pytest -q` 48 passed; `terraform fmt -check` OK, `validate` OK, `plan` = No changes; tracked-tree clean (no .env/state/tfvars in Git); ruff still not installed locally (pre-existing since F007).
- Headed demo: operator confirmed "demo works" after UI-fix redeploy (all-modes-correct question retested in 3 modes).
- Known recorded limits (not gaps vs spec): answer-LLM nondeterminism on literal-ID evidence (CLI-identical, proven); dense exact-ID weakness (F002-documented); 12 GiB data volume kept (shrink rejected by operator); service private-only via SSH tunnel per A003 (public HTTPS deferred); EC2 auto public IP churns on stop/start (A010 from F007); local tfstate remains sole record — backup still advised.
- Live state at converge: ECR `nse-rag` (immutable tags, images `3e7feb9...` + `46aa97f...`), EC2 container running `46aa97f...` on 127.0.0.1:8000 with `--restart unless-stopped`, hop-limit 2, secrets via SM entrypoint.
