- Always read `.current` to establish the active feature and its authoritative requirements, plan, TODO, and journal; Keep `.current` local
- Ignore `docs/user/` entirely: do not read, write, search, stage, or commit it.
- **Architecture:** Respect established architecture and compatibility constraints. Record new decisions and deviations in the approved plan.
- **Branch/docs:** One feature branch at a time. Keep all feature documents in `docs/`:
  - `docs/00x-<feature>-requirements.md` — Canonical feature requirements.
  - `docs/00x-<feature>-plan.md` — Approved implementation plan.
  - `docs/00x-<feature>-todo.md` — Canonical task/status source.
  - `docs/00x-<feature>.md` — Durable implementation journal: decisions, facts, changes, failures, configuration and evidence.
  - `docs/tutorial-00x-<feature>.md` — User-facing tutorial; create on request or completion. Append, never overwrite.
- **Project state:** Never duplicate task status across documents. Keep plan/TODO aligned. Journal implementation history, not task status.
- **Testing:** Maintain unit, integration and deployment smoke tests. Track implementation, automated testing and real-world verification separately. Use prescribed environments (`uv` for Python). Convert repeatable manual checks/fixes into regression tests. Record commands, results and evidence in the journal. Never claim unverified success.
- **Git status:** Check `git status` before each top-level TODO. If dirty, inspect and ask how to proceed. Never silently carry, overwrite or discard changes.
- **Git:** Stage only task-related files; review staged diffs and run `git diff --cached --check`. Commit completed TODOs only after all relevant tests and verification pass. Push each commit to the feature branch's remote. Never force-push without approval.
- **Infrastructure/security:** Terraform/Pulumi plan allowed. Human approval REQUIRED for apply, destroy, IAM/security changes and destructive operations. Document affected resources and exact IAM actions. Never expose, modify or transmit secrets, credentials, tokens or personal data without permission.
- **Debugging:** State failure, hypothesis, evidence, smallest experiment and expected result before troubleshooting. One hypothesis per experiment. Preserve useful logs/reproductions; avoid speculative fixes.
- **Efficiency:** Minimize tokens/tool calls. Read only relevant files. Keep responses concise.
- **Communication:** Always answer in simple, plain English and keep it concise — short sentences, everyday words, no jargon without a quick explanation.
- **Agent answer model (permanent):** all agent work that calls an LLM (grounded answers, claim checks, question answering) uses OpenCode Go's `muse-ember-1.1` via `https://opencode.ai/inference/go/openai/v1` — never `gpt-4.1-mini`. Key from `OPENCODE_API_KEY` (EC2: `EMBEDDING_API_KEY` secret); chat calls need an `x-opencode-session` header. Implemented in `src/nse_rag/answer.py` (`_OpenCodeGoLLM`).
- **No human file review:** The user will never review files by eye. Never ask the user to check, label or approve individual files/documents. Agent reviews REVIEW/uncertain files itself when needed (read the PDF text, then keep/drop with a recorded reason).

## Workflow
- Use `$orchestrate` for feature development.
- After plan approval, execute automatically through convergence.
- Invoke `$decide` before asking the user about decisions.
- Respect all project rules and approval gates.

- **Exact commands:**
  - Python tests: `uv run pytest`
  - JS tests: `pnpm test`
  - Regenerate contracts: `pnpm --filter contracts gen`
  - Client typecheck: `pnpm --filter client typecheck`
  - Lint/format (Python): `uv run ruff check .` / `uv run ruff format .`

- **Strict tenant isolation:** Every tenant/chamber-scoped query and cache key must include tenant id; never leak data across tenants. Default-deny cross-tenant access.
- **Secrets:** Load only via `pydantic-settings` from `.env` (see `.env.example`); never commit secrets.
- **Local PostgreSQL checks:** Always invoke `psql` with `-w` and `PGCONNECT_TIMEOUT=5` so missing credentials fail fast instead of hanging on an invisible password prompt; supply passwords only via `PGPASSWORD`/`.env`, never hardcode or commit them.
- **Python:** Never use multi-line f-strings (SyntaxError risk).

## AWS & Terraform Engineering

### AWS Infrastructure Tooling

Use installed AWS tools only when relevant to the task.

| Tool | When to use |
|---|---|
| AWS `aws-core` plugin | AWS service documentation, architecture guidance and AWS operations |
| Terraform skill | Writing, reviewing and maintaining Terraform configurations |
| IAM Policy Validator | Validate IAM policies for correctness and least privilege before deployment |
| Terraform MCP Server | Inspect Terraform resources, providers, state and execution context when supported |

### Engineering Rules
1. Terraform is the sole IaC tool. Do not introduce CDK or CloudFormation.
2. Prefer Terraform skill guidance for all infrastructure changes.
3. Validate generated IAM policies using IAM Policy Validator.
4. Review `terraform plan` before every apply.
5. Never apply infrastructure changes without explicit approval.
6. Use AWS documentation through `aws-core` when AWS-specific behavior needs verification.
7. Use Terraform MCP Server when it provides useful additional context; do not invoke it unnecessarily.
8. Never hardcode AWS credentials or secrets in Terraform files or source code.

### Scope
These tools are optional engineering aids, not runtime dependencies of nseiq. Use them selectively based on the task.

## PAIL bugs
- Mac httpx->PAIL: `trust_env=False` (system proxy `127.0.0.1:8000` drops `*.ts.net`; curl unaffected).
- Any time a PAIL bug comes up (server, registry, models, MCP tools), add it to `~/repo/pail/docs/pail-bugs.md`: symptom, evidence, root cause, fix, status. Append new entries; never rewrite existing ones.
- Use PAIL (amd64) for building Docker images; never build amd64 images on this Mac (Apple Silicon emulation is slow/stuck).

## Long-running processes
- Any process expected to run >20 minutes (crawls, harvests, bulk jobs) MUST be caffeinated on macOS (idle sleep freezes background work): run `caffeinate -dimsu` for the duration, e.g. in a dedicated tmux session (`tmux new-session -d -s caffeinate "caffeinate -dimsu"`), and kill it when the job finishes. Verify with `pmset -g assertions` if unsure.
