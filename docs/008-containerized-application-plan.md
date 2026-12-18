# F07.2 — Containerized Application — Plan

## Decisions
- A001 DECIDED (spec R001/R004): new thin `src/nse_rag/api.py` FastAPI app reusing `open_local_indexes` (opened once at startup), `retrieve`, `answer_from_passages`. CLI unchanged (its dense default stays; API default is `hybrid` per R004). Defaults candidate_top_k=20, top_k=5.
- A002 DECIDED (fail-closed): queries serialized behind one lock (shared Chroma/BM25 state + sequential Cohere pacing, R006). Health: `GET /health` → 503 until indexes open, then `{status,node_count}`. Missing index at startup → container fails to start (no fake output).
- A003 DECIDED — exposure (R005) operator-approved option 1: private only: bind container to `127.0.0.1:8000` on EC2, access via SSH tunnel; NO security-group change, NO public port, deferred HTTPS decision. Alternative public HTTPS+basic auth rejected for now. Volume shrink 12->8 GiB considered 2026-12-18 and REJECTED by operator: keep 12 GiB (in-place shrink impossible per AWS CLI docs: target >= existing; savings ~$0.46/mo not worth migration risk).
- A004 DECIDED: FastAPI added as a runtime dependency in `pyproject.toml` + `uv.lock` refresh (spec explicitly requires FastAPI). UI = single inline HTML page served by FastAPI (no framework, no build step).
- A005 DECIDED: Dockerfile multi-stage `python:3.14-slim` (amd64); builder runs `uv sync --locked --no-dev` (copy lock+pyproject+src), runtime copies venv+src, non-root user, `EXPOSE 8000`. `.dockerignore` excludes `data/`, `.env`, `.venv`, `.git`, tfstate/tfvars. Risk: pystemmer may need a compiler on amd64 (F007 needed `cc` on host) — builder stage may apt-install `build-essential`; decided by build experiment, smallest fix.
- A006 DECIDED: secrets inside container via the F007 loader logic reused as entrypoint wrapper (`infra/ec2/load_secrets.py` logic exec'ing uvicorn with env injected; IMDSv2 hop limit is 1, which permits one container hop — VERIFY on instance). Locally, pre-set env vars pass through; loader only runs when keys absent. Fallback if IMDS-from-container fails: host loader wraps `docker run` env injection (documented, values never logged/persisted to disk). Never `.env` into image/EC2.
- A007 DECIDED: data mount read-only first (`/mnt/nse-rag-data/work/nse-rag/data/index` → `/app/data/index:ro`, likewise pdfs/metadata if needed — only index is opened at runtime). Experiment: Chroma `PersistentClient` on a read-only dir; if it fails, smallest change = RW mount of index only, documented. No ingest on startup (entrypoint never calls it).
- A008 DECIDED: Terraform adds `aws_ecr_repository` (private, `MUTABLE`→immutable tags, scan_on_push) + ONE new inline role policy `aws_iam_role_policy.ecr_pull` on existing `aws_iam_role.ec2`: `ecr:GetAuthorizationToken` on `*` (AWS requires it), `ecr:BatchCheckLayerAvailability|GetDownloadUrlForLayer|BatchGetImage` on the repo ARN only. Secrets policy untouched. Outputs: `ecr_repository_url`. GATED: apply needs explicit approval; operator currently lacks ECR perms (verified AccessDenied on DescribeRepositories) — apply may stop with exact error; no workaround, no permission broadening.
- A009 DECIDED: Docker installed on EC2 manually (apt, documented runbook; user_data untouched so no instance replacement/restart semantics change). Container run via plain `docker run -d --restart unless-stopped` (no compose dependency unless needed) bound per A003.
- A010 DECIDED (gates): UI feature → headed-browser demo gate before `$converge`/`$merge` (autopilot gates.md). Terraform MCP/AWS MCP/Terraform skill/IAM Policy Validator: F007 recorded unavailable/denied — recheck cheaply at implementation; if still unavailable use Terraform CLI + official AWS docs and record validation BLOCKED, not passed.

## P001 — API + UI (src/nse_rag/api.py, tests/test_api.py)
- P001.1 `POST /api/query {question, mode=hybrid, candidate_top_k=20, top_k=5}` → `{answer, insufficient_evidence, references[{source_id,circular_id,title,date,page_number,passage}], claims[{claim,status,references[]}], validation_note}` mirroring CLI output fields exactly.
- P001.2 `GET /health`; `GET /` serves minimal HTML (question box, mode select default hybrid, results rendering citations/passages/claim statuses, insufficient-evidence message). No keys in page/responses/logs.
- P001.3 Empty question → 422/400 (no retrieval call). Unknown mode → 422 (enum). Index-open failure → 503 health.
- P001.4 Tests with injected fake indexes/retrieve/answer (existing CLI test pattern): mode passthrough+default, response shape incl. claim statuses, insufficient-evidence, validation errors, health states. Real-index smoke stays local/manual (needs keys; never print them).

## P002 — Container (Dockerfile, .dockerignore, entrypoint reuse)
- P002.1 Build `linux/amd64` locally (buildx), run with local index mount (ro experiment A007) + local env injection; smoke: `/health`, `/`, one API query per mode if credits allow (otherwise dense requires OpenAI embed — record honestly).
- P002.2 Image audit: no `.env`/data/keys in layers (`docker history`/inspect names only).

## P003 — Terraform ECR + IAM (infra/terraform)
- P003.1 `terraform fmt/validate/plan`; expected: +1 ECR repo, +1 inline policy, +output; 0 destroy/replace. Show plan; apply ONLY on explicit approval (separate gate). Push image manually (`aws ecr get-login-password | docker login`, tag = commit SHA, push).
- P003.2 On instance: install Docker (runbook), `aws ecr get-login-token` via instance role, pull, run per A003/A006/A007, verify `/health` + 3 modes via loader path, no ingest, parity intact.

## P004 — Docs/close-out
- Journal `docs/008-containerized-application.md`: evidence split (automated/local/EC2), IAM validation status honest, exposure decision, exact manual commands. README/container runbook section. `$converge` → headed demo → `$merge`.

## Compatibility matrix
Host EC2 Ubuntu 24.04 x86_64 VERIFIED (F007). Local host arm64 macOS — amd64 image evidence requires buildx emulation locally + real run on EC2 (acceptance). Python 3.14 VERIFIED (lock). GPU: none needed.

## Risks
pystemmer build on slim (A005 experiment); Chroma ro-mount (A007 experiment); IMDS hop from container (A006 verify); ECR apply AccessDenied for operator (A008 stop); 2 GiB RAM container+index on t3.small (F007 litmus OK without container — watch on-instance); OpenAI credits for live mode checks.

- A011 DECIDED (build failure fix): builder venv console scripts embed `#!/app/.venv/bin/python`; runtime copied venv to `/opt/venv` so `uvicorn` exec failed ENOENT. Fix: runtime venv at `/app/.venv` (same path), entrypoint execs `sys.executable -m uvicorn` (no shebang reliance), ENTRYPOINT pinned to `/app/.venv/bin/python`.
- A012 DECIDED (operator-directed remaining-tasks order): local verify -> push ECR (tag = commit SHA after fix commit) -> EC2 deploy via instance role -> verify 3 modes via SSH tunnel -> restart persistence (`--restart unless-stopped`; Docker service enabled on boot) -> docs/commit. No Terraform changes in this phase (ECR+pull policy already applied, verified live).
- A013 DECIDED — `http_put_response_hop_limit` 1->2 (Terraform, in-place): container IMDSv2 token PUT timed out at hop 1 on EC2 (verified). Hop 2 is the standard container setting; IMDSv2 still required, credentials never leave the instance.
- A014 DECIDED — container runs `--user 1000:1000` (host EBS owner) with RW index mount: Chroma SQLite requires write access to its directory; app code only reads (no ingest). Read-only mount proven impossible (host experiment, InternalError).
