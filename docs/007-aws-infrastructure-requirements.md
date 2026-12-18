# F007 — AWS Infrastructure & Linux Validation — Requirements

Source spec: `docs/feat/F07.1-aws-infrastructure.md` (gitignored local input).
Autopilot run: `$autopilot docs/feat/F07.1*.md` with `--only=F07.1`.

## Objective

Provision the smallest practical AWS environment for NSE RAG and verify Linux
compatibility before containerizing or deploying the application.

## Scope

- One Linux x86_64 EC2 instance.
- Persistent EBS storage for the corpus and existing index.
- Minimal network and IAM configuration.
- Terraform-managed infrastructure.
- Linux x86_64 compatibility validation.

### R001 — EC2 instance

- One `t3.small` (2 vCPU, 2 GiB RAM), x86_64. Ubuntu Server.
- AWS Region configurable; used consistently.
- No load balancer, autoscaling or multi-instance architecture.
- Public IPv4 for initial access. SSH inbound restricted to administrator IP.
- Expose only ports required for the application; HTTPS for public access.

### R002 — Persistent storage

- Initial 12 GiB `gp3` EBS volume; verify actual disk usage before finalizing.
- Mount at a stable path. Keep on EBS: `data/pdfs/`, `data/metadata/`,
  `data/index/` (Chroma + `nodes.jsonl`).
- No reliance on instance-local storage for persistent data.
- Manual EBS snapshots supported; no S3 dependency for normal operation.

### R003 — Linux x86_64 compatibility litmus test

- Validate on Linux x86_64 before building/deploying the Docker image (F008).
- Preserve Python 3.14, `.python-version`, `uv.lock`.
- Run `uv sync --locked` and `uv run pytest -q`.
- Reopen existing index; verify Chroma/BM25 node-ID parity.
- Representative queries in `dense`, `hybrid`, `hybrid-rerank` modes.
- Record failures; resolve compatibility issues before F008.
- Do not re-ingest or regenerate embeddings.

### R004 — Infrastructure as Code

- EC2, EBS, security group, required IAM resources and outputs in a small
  Terraform configuration under `infra/terraform/`.
- Official AWS provider; pin compatible versions.
- Region, instance type, disk size, administrator IP and other
  environment-specific values configurable.
- Local Terraform state initially; state and variable files out of Git.
  No S3 backend or state-locking for this single-operator deployment.
- `terraform fmt -check`, `validate`, `plan`; review plan before applying.
- No `terraform apply`/destroy without explicit operator approval.

### R005 — AWS tooling

Use when available: AWS `aws-core` plugin, Terraform skill, Terraform MCP
Server, IAM Policy Validator. If unavailable, do not claim use; fall back to
official AWS docs, Terraform CLI checks, and IAM Access Analyzer policy
validation (`aws accessanalyzer validate-policy`). Never substitute an
unrelated plugin for `aws-core`.

Tool availability recheck (2026-12-18, autopilot preflight):
- Terraform CLI v1.17.2, AWS CLI 2.40.2: present. AWS CLI configured,
  region `ap-south-1` (account id not recorded here).
- AWS MCP server (aws-core operations/docs): present in this session.
- Terraform MCP Server: present in session tool list; registry version
  lookup call returned unsupported — provider latest verified via the
  Terraform Registry API instead (aws 6.75.0).
- Terraform skill / IAM Policy Validator: not present → Access Analyzer
  fallback for any future custom policy (none in F007, see plan A003).

### R006 — Secrets Manager (added 2026-12-18, supersedes A003/A009)

- Runtime secrets live in AWS Secrets Manager, never in a `.env` file on
  EC2. Terraform creates the empty secret containers named
  `nse-rag/openai-api-key` and `nse-rag/cohere-api-key`; the operator seeds
  values out-of-band from the local `.env` via the AWS CLI on the operator
  machine. Values never enter Terraform state/code, Git, or instance files.
- The EC2 instance role (attached via instance profile) has read-only
  access only: `secretsmanager:GetSecretValue` on
  `arn:aws:secretsmanager:ap-south-1:<account>:secret:nse-rag/*`.
  No write/delete/ListSecrets permissions.
- EC2 startup/configuration retrieves secrets at run time
  (`infra/ec2/load_secrets.py`, stdlib-only, IMDSv2 instance-role
  credentials, SigV4) and exposes them only as environment variables of
  the child process. Secret values are never logged or persisted.
- `.env` remains local-only: gitignored, and excluded from every
  deployment transfer (rsync must use `--exclude='.env'`).
- Disclosure carried forward: an earlier litmus rsync inadvertently
  included the root `.env` on the instance (contents never read/printed/
  used). That pre-existing file is NOT used by the Secrets Manager design
  and is flagged for operator-directed removal; it is not deleted as part
  of an apply without explicit operator approval.

## Acceptance criteria

- EC2 reachable through intended network rules.
- EBS mounted with sufficient capacity for PDFs, metadata, index, runtime.
- Terraform passes fmt, validate, plan review.
- IAM policies validated, least-privilege: Secrets Manager read-only
  `GetSecretValue` on `nse-rag/*` only (R006/A011); Access Analyzer
  validation attempted (unavailable to operator user — see journal).
- Secrets Manager containers exist with the `nse-rag/` prefix; values
  seeded from local `.env` out-of-band; `.env` absent from Git and from
  all future deployment transfers; EC2 startup loader fetches secrets
  without logging/persisting values (`--check-only` smoke).
- Linux x86_64 dependency install and automated tests pass.
- Existing index opens with Chroma/BM25 node-ID parity intact.
- Representative queries work in all three retrieval modes.
- Linux results recorded separately from local/CI results.

## Out of scope

ARM/Graviton; Docker/deployment; ingestion/embedding generation; load
balancers, autoscaling, NAT, RDS, managed vector DBs; remote state;
multi-environment modules; HA/multi-region.
