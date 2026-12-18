# F007 — AWS Infrastructure & Linux Validation — Plan

Status: AWAITING_APPROVAL (autopilot group gate, F07.1 only).
Requirements: `docs/007-aws-infrastructure-requirements.md`.

## Approach (P001)

P001.1 Terraform under `infra/terraform/`: `versions.tf`, `variables.tf`,
`main.tf`, `outputs.tf`, `terraform.tfvars.example`; real `terraform.tfvars`,
state, `.terraform/` gitignored; `.terraform.lock.hcl` committed.
P001.2 Resources: data-source latest Ubuntu 24.04 LTS amd64 AMI (Canonical
099720109477), `aws_vpc` data source = default VPC, `aws_security_group`,
`aws_key_pair` (public key only, from gitignored tfvars), `aws_instance`
(t3.small, public IPv4, root gp3 encrypted), `aws_volume` (data gp3
encrypted, `prevent_destroy` via lifecycle where compatible) +
`aws_volume_attachment` at `/dev/sdf`, mounted at `/mnt/nse-rag-data` via
fstab entry in `user_data` (device UUID from instance metadata script is
non-deterministic — mount by volume device name with `nofail`).
P001.3 No IAM role/policy in F007 (A003). No S3 backend. Local state.
P001.4 Static gates: `terraform fmt -check -diff`, `validate`, `plan`
(reviewed by operator before any apply).
P001.5 Apply gate: separate explicit approval after plan review.
P001.6 Linux litmus on the instance: install uv, rsync repo (no `.venv`,
no secrets) + `data/` (2.8 GiB measured) to EBS mount; `uv sync --locked`;
`uv run pytest -q`; parity check script (existing eval parity approach);
representative queries (A007 credential gate).
P001.7 Record commands/results separately in journal; smoke-verify SSH-only
reachability, mount persistence across stop/start if operator approves.

## Decisions (A00x) — approved 2026-12-18 unless marked OPEN

- A001 Region `ap-south-1` — from configured AWS CLI (`aws configure`).
  Evidence: operator confirmed CLI configured. Mumbai suits NSE corpus.
- A002 Security group: ingress tcp/22 from `0.0.0.0/0` — OPERATOR OVERRIDE
  2026-12-18: operator chose open SSH over the recommended SSM/no-port and
  admin-IP options. This CONTRADICTS R001 ("restrict SSH to administrator
  IP"); deviation accepted by operator, recorded here + journal. Key-only
  auth (no password). No 80/443 until F07.2. Egress: allow-all (apt/uv/rsync).
- A003 No IAM instance role or custom policy in F007 — nothing needs AWS
  APIs yet (deviation from R004 "required IAM resources": none required;
  ECR-pull role arrives in F008/F07.2 with Access Analyzer validation).
- A004 Volumes: root gp3 10 GiB encrypted `delete_on_termination=true`;
  data gp3 12 GiB encrypted `delete_on_termination=false` (preserve data).
  12 GiB fits measured 2.8 GiB corpus; both sizes are variables.
- A005 AMI VERIFIED-by-plan: data source Ubuntu Noble 24.04 amd64;
  confirm resolved AMI id/architecture in reviewed `terraform plan`.
- A006 SSH key pair: DECIDED (recommended default) — dedicated local
  keypair `~/.ssh/id_ed25519_nse_aws`; private key stays local/0600, never
  committed; only `.pub` referenced via gitignored tfvars. No AWS key
  pairs existed in ap-south-1.
- A007 RESOLVED — no admin CIDR. Operator removed the SSH restriction
  (see A002 override). No personal IP recorded in tfvars/code.
- A008 Provider: `hashicorp/aws` `>= 6.0, < 7.0` (registry latest 6.75.0
  at plan time; lock file pins exact). Terraform CLI v1.17.2 local.
- A009 Litmus credentials: parity + offline checks on EC2; credentialed
  queries (OpenAI/Cohere) run with keys only if operator explicitly
  approves placing `.env` on the instance — otherwise run locally
  against the same index and correlate. No secrets transmitted by default.
- A010 Public IPv4: auto-assigned; released on stop (EBS data persists).
  Elastic IP deferred (cost) until F07.2 need is proven.

## Compatibility matrix

| Item | Class | Evidence |
|---|---|---|
| Instance arch x86_64 / t3.small | ASSUMED→plan | AMI data source + plan review (A005) |
| Python 3.14 + `uv.lock` on Ubuntu 24.04 | UNKNOWN | litmus P001.6; uv installs managed Python |
| chromadb/BM25 native wheels amd64 | UNKNOWN | litmus P001.6 (local host is arm64 macOS — not evidence) |
| 2 GiB RAM for pytest/Chroma load | RISK | possible OOM; no swap in spec — escalate if hit, do not silently add |

## Risks / mitigations

- OOM on t3.small during pytest/index load → capture failure, escalate (no speculative fixes).
- Dynamic admin IP locks operator out of SSH → SG change needs approved apply; documented in journal.
- Local state loss → state file is the record; back up `terraform.tfstate` manually (path gitignored); EBS data volume `delete_on_termination=false`.
- Public IPv4 changes on stop/start → consumers use new DNS/IP each start until EIP decision (A010).

## Affected files

New: `infra/terraform/*.tf`, `terraform.tfvars.example`, `.gitignore`
additions (state/tfvars), `docs/007-aws-infrastructure*.md`.
No application code changes expected; litmus fixes, if any, are scoped
compatibility fixes with regression tests.

## Acceptance validation

fmt/validate/plan clean → operator-approved apply → SSH smoke →
mount/`df` evidence → `uv sync --locked` → `uv run pytest -q` →
parity check → 3-mode representative queries → journal evidence.
Automation green ≠ real-world verified; tracked separately.
