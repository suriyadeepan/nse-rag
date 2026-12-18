# F007 — AWS Infrastructure & Linux Validation — Journal

Implementation history, decisions, evidence. Task status lives only in the TODO.

## 2026-12-18 — Autopilot preflight + planning

- Scope `--only=F07.1` from `docs/feat/F07.1*.md`. F07.2/F07.3 untouched.
- Preflight: `main` initially dirty (AGENTS.md, docs/journal.md untracked docs);
  operator committed as `d7b514b` (pushed) and gitignored `docs/feat/` (local specs).
  Branch `feat/aws-infra` cut from clean main. `.current` → F007 (local only).
- Evidence: AWS CLI configured, region ap-south-1; no key pairs, no instances in
  region; default VPC 172.31.0.0/16 present. Corpus measured 2.8 GiB
  (pdfs 2.0G, metadata 102M, index 720M) vs 12 GiB data volume (A004).
  Local host arm64 macOS ≠ Linux evidence. Terraform CLI v1.17.2,
  AWS provider registry latest 6.75.0 (2026-12-18). Terraform MCP version
  lookup unsupported in session → Registry API fallback used.
- Decisions A001–A010 in plan; A006/A007 OPEN pending operator. A003 is a
  recorded deviation from R004 wording (no IAM resources required yet).
- Not yet verified: AMI/arch (needs plan), Linux litmus (needs apply approval),
  2 GiB RAM sufficiency. No infrastructure created; no secrets touched.

## 2026-12-18 — Operator override: SSH ingress open (contradicts R001)

- Operator asked why an IP was needed (preflight observed public egress
  61.2.55.178 /32 via ipify). Options presented: (1) no SSH port + SSM
  Session Manager [recommended], (2) SSH tcp/22 open to 0.0.0.0/0.
- Operator explicitly chose (2). Recorded as deviation from R001 in plan
  A002/A007. Mitigations that remain: key-only auth (password auth
  disabled by Ubuntu default + key pair), IMDSv2 required, no other
  ingress ports. Residual risk accepted by operator: port-22 scanning /
  attempted logins from the internet.
- A006 resolved to the recommended dedicated keypair
  `~/.ssh/id_ed25519_nse_aws` (public key only enters gitignored tfvars).

## 2026-12-18 — Terraform written; fmt/validate/plan clean (NOT applied)

- Dedicated keypair generated locally `~/.ssh/id_ed25519_nse_aws` (0600;
  only .pub referenced from gitignored tfvars). `infra/terraform/`:
  versions/variables/main/outputs + tfvars.example; lock file pins
  hashicorp/aws 6.75.0. State/tfvars/.terraform gitignored.
- Evidence: `terraform fmt -check -diff` OK; `validate` OK after removing
  `delete_on_termination` from `aws_volume_attachment` (unsupported in
  provider v6; standalone volume is not deleted with instance anyway);
  `plan` = 5 to add, 0 to change, 0 to destroy. Resources: key pair,
  security group (22 from 0.0.0.0/0 per A002 override; all egress),
  t3.small instance, 12 GiB encrypted gp3 data volume (+attachment),
  root gp3 10 GiB encrypted. Resolved AMI:
  ami-07a348a62693d5f3f ubuntu-noble-24.04-amd64-server-20261211 (A005
  verified by plan output). IMDSv2 required. Data volume mount via
  user_data fstab UUID at /mnt/nse-rag-data (mkfs only if blank).
- Saved plan: /tmp/f007.tfplan (local only). NO apply performed —
  awaiting explicit operator approval of this reviewed plan (T005 gate).
- Not yet verified: actual provisioning, SSH reachability, EBS mount,
  Linux litmus (T006-T010). Plan-green is not deployment success.

## 2026-12-18 — Applied; Linux litmus partial (T010 gated)

- Operator approved apply. `terraform apply /tmp/f007.tfplan`:
  5 added, 0 changed, 0 destroyed. Instance i-034bd6ce22c286f83
  (t3.small, ap-south-1a), public IP/DNS in tfstate outputs, data volume
  vol-0974af37315b240ea 12 GiB. SG sg-05e785588ed72b4da verified via AWS
  CLI: single ingress tcp/22 from 0.0.0.0/0 (A002 override).
- BUG FOUND + fixed live: cloud-init `scripts_user` failed —
  "/dev/sdf does not exist". Nitro exposes the volume as NVMe
  (nvme1n1, blank 12 GiB). Hypothesis (device-name mapping) confirmed by
  lsblk + cloud-init log. Manual mount done (mkfs.ext4 on verified blank
  nvme1n1, fstab UUID, /mnt/nse-rag-data, 12G ~1% used). Terraform
  user_data patched to discover nvme*n1/sdf excluding root disk;
  `plan` shows 1 in-place user_data change — apply of that fix is
  approval-gated (AGENTS.md), pending operator.
- DISCLOSURE: repo rsync to the instance inadvertently included the
  root `.env` (rsync of ./ without a .env exclude; 251 bytes, contents
  never read/printed). App does not auto-load .env (no dotenv in src),
  so keys were not used. Awaiting operator decision: use it for T010
  credentialed queries on-instance, or delete it from the instance and
  run queries locally (A009).
- Litmus (on-instance, /mnt/nse-rag-data/work/nse-rag, x86_64):
  transfer 3.0 GB (data 2.8 GiB; EBS 26% used). First `uv sync --locked`
  FAILED: pystemmer build needs `cc`. Fix: apt install build-essential
  (instance setup only, no code change). Retry OK: Python 3.14.11.
  `IS_TESTING=1 uv run pytest -q` -> 35 passed in 10.83s, no OOM (1.9 GiB).
  Parity (MockEmbedding, offline): chroma_count=36853, bm25_nodes=36853,
  index_node_count=36853, PARITY_OK=True. No re-ingest performed.
- Not yet verified: T010 queries in dense/hybrid/hybrid-rerank (needs
  OpenAI/Cohere keys — gated above); mount persistence across
  stop/start (needs the pending user_data apply + restart).
