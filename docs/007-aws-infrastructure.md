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
