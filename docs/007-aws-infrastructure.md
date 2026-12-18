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
