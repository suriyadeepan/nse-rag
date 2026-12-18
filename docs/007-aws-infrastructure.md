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

## 2026-12-18 — Secrets Manager redesign (R006/A011); previous .env-on-instance path rejected

- Failure/hypothesis: earlier plan A009 allowed (with operator approval) placing `.env` on the instance for T010 queries; the litmus rsync had already inadvertently included it (disclosure above). Operator directed: use AWS Secrets Manager instead — do NOT copy `.env` to EC2 even temporarily or delete-after-copy. Hypothesis: instance-role + Secrets Manager removes file-based secrets entirely while keeping the existing CLI (env-var based) unchanged.
- Tool availability (requirement 5): Terraform MCP (`get_latest_provider_version`, `search_provider_docs`) and AWS MCP (`search_documentation`) returned "unsupported call" in this session; Terraform skill / IAM Policy Validator not present. Fallback used: Terraform CLI (fmt/validate/plan + `providers schema` — provider v6 uses `recovery_window_in_days`, not `recovery_window_days`), AWS CLI, and structural IAM scope verification. Access Analyzer `validate-policy` was attempted on the planned policy and DENIED for the operator user (`access-analyzer:ValidatePolicy` not authorized) — recorded as unavailable, not passed.
- Terraform changes (NOT applied): `aws_secretsmanager_secret.app` for `nse-rag/openai-api-key` + `nse-rag/cohere-api-key` (empty containers, `recovery_window_in_days=7`; values seeded out-of-band, never in TF state/code), `aws_iam_role.ec2` (ec2.amazonaws.com assume-role), `aws_iam_policy.secrets_read` = single statement `secretsmanager:GetSecretValue` on `arn:aws:secretsmanager:ap-south-1:<account>:secret:nse-rag/*` (no write/delete/List), role-policy attachment, instance profile attached to `aws_instance.this`. New outputs: role name, secret names, policy ARN. Existing instance has no IAM profile today (verified via AWS CLI: `IamInstanceProfile: null`).
- Evidence: `terraform fmt -check -diff` OK; `validate` OK (after fixing v6 attribute name above); `plan` (saved /tmp/f007-sm.tfplan, local only) = 6 to add, 1 to change (instance in-place: iam_instance_profile + previously pending NVMe user_data fix), 0 to destroy. Planned policy extracted from plan JSON and scope-checked programmatically: Action==[GetSecretValue], Resource==[...:secret:nse-rag/*]. Operator permission probe: `describe-secret`/`get-secret-value` for both names return ResourceNotFoundException (authorized, secrets absent); `secretsmanager:ListSecrets` denied.
- Startup loader: `infra/ec2/load_secrets.py` (stdlib-only; instance has no AWS CLI/boto3 — verified). IMDSv2 credentials → SigV4 `GetSecretValue` → env vars → `exec` child command; `--check-only` prints env/secret NAMES + OK/FAIL only. Values never logged/persisted. `tests/test_load_secrets.py`: 8 passed locally (signing determinism, env mapping, required/optional handling, no-value-in-output assertions). Live IMDS/Secrets Manager fetch UNVERIFIED until approved apply + seeding.
- Docs updated consistently: requirements R006 + acceptance, plan A011 (A003/A009 superseded) + P001.8 seeding steps, TODO T013–T015, README EC2 note. `.env` remains gitignored and must be excluded from transfers (`--exclude='.env'`).
- Pre-existing inadvertent on-instance `.env` (`/mnt/nse-rag-data/work/nse-rag/.env`, contents never read/printed): left untouched by this change; flagged for explicit operator-directed removal decision (T015). It is not used by the Secrets Manager path.
- NO `terraform apply` performed. Affected resources if approved: +2 Secrets Manager secrets, +IAM role/policy/attachment/profile, ~instance (profile + user_data; plan shows public IP known-after-apply, expect IP change on restart). Awaiting explicit operator approval of /tmp/f007-sm.tfplan (re-plan fresh before apply).
- Loader live smoke (code-only transfer, no `.env`): copied `load_secrets.py` alone to the instance; `py_compile` OK on x86_64; `--check-only` exits 1 with "could not obtain instance credentials/region" (expected: no role attached yet, IMDS credentials endpoint 404) and prints no secret material; bare invocation exits 2 with usage. Live fetch remains unverified until T015.

## 2026-12-18 — Apply executed (partial): user_data fix LIVE + mount persistence proven; IAM policy blocked on operator permissions

- AUTOPILOT status: ESCALATE (one blocker below). Operator approved apply ("apply it").
- Failure 1 (apply interruption): first `apply` of the saved plan was killed mid-flight (harness process-group), leaving both Secrets Manager containers created remotely but absent from state and the IAM role uncreated. Recovery (no destructive action): `terraform import` of both existing secrets by ARN, then re-plan = 4 to add / 3 to change / 0 to destroy, then foreground apply.
- Failure 2 (IAM permissions): `aws_iam_policy.secrets_read` creation FAILED — operator user `nse_rag_user` lacks `iam:CreatePolicy` ("no identity-based policy allows the iam:CreatePolicy action"). Role, instance profile, both secrets, and the instance update DID complete and are in state. Remaining plan: **2 to add, 0 to change, 0 to destroy** (`aws_iam_policy.secrets_read` + `aws_iam_role_policy_attachment.secrets_read`). Granting `iam:CreatePolicy` (+`iam:TagPolicy` for default tags) and `iam:AttachRolePolicy` to the operator, or creating the policy by an admin, unblocks the re-apply. Blocked-on-action recorded here per AGENTS.md infra gate.
- user_data fix (pending item 2 from earlier journal): NOW APPLIED + PROVEN. Instance i-034bd6ce22c286f83 restarted during the in-place update (new public IP in tfstate outputs, 65.2.183.133 at apply time; changes on future stop/start per A010). Post-restart evidence via SSH: `cloud-init status: done` (previously `error`), `/dev/nvme1n1` mounted at `/mnt/nse-rag-data` (12G, 3.5G used), fstab UUID entry present, prior workdir/data intact on EBS. This answers "has the user_data restart/persistence fix been done": yes — code fix applied by Terraform, boot script ran clean, mount survived the restart.
- Seeding (T015 partial): both secret values seeded from the operator's local `.env` via the AWS CLI on the operator machine (`put-secret-value` with a 0600 temp cli-input-json file, deleted immediately; values never printed). Operator has scoped Secrets Manager put permission. `.env` was NOT copied to EC2.
- Loader bug found live + fixed: first on-instance `--check-only` failed HTTP 400 `UnknownOperationException` — hypothesis: missing `X-Amz-Target` header on the JSON-RPC call. Fix: added `X-Amz-Target: secretsmanager.GetSecretValue` to headers + SigV4 signed headers; test updated; 8/8 loader tests pass. Retest on instance: HTTP 400 `AccessDeniedException` for both secrets — request format correct, failure now solely the missing instance-role policy (Failure 2). No values printed in any check.
- Not yet verified: successful secret fetch by instance role, T010 queries (blocked on Failure 2). Pre-existing inadvertent on-instance `.env` still present and unused (flagged earlier; removal awaiting operator direction).

## 2026-12-18 — Inline role policy applied; all three retrieval modes verified on-instance (T010 complete)

- Gate check first: `aws iam list-role-policies --role-name nse-rag-f007-ec2` returned `{"PolicyNames": []}` (authorized, empty) — proceeded. Terraform MCP/skill unavailable in session (unsupported call, as before); Terraform CLI fallback.
- Change (operator-directed): removed the never-created managed-policy design (`aws_iam_policy.secrets_read` + attachment — operator lacks `iam:CreatePolicy`) and replaced with ONE inline `aws_iam_role_policy.secrets_read` (`nse-rag-f007-secrets-read`) on `aws_iam_role.ec2`: single statement `secretsmanager:GetSecretValue` on `arn:aws:secretsmanager:ap-south-1:025232685609:secret:nse-rag/*`. No user-permission changes, no destroy. Output renamed to `secrets_read_inline_policy_name`.
- Plan gate: exactly **1 to add, 0 to change, 0 to destroy** (saved /tmp/f007-inline.tfplan). Apply: `Creation complete after 2s`, APPLY_EXIT=0 — `iam:PutRolePolicy` authorized. Verified via `aws iam get-role-policy`: exact document above (account resolved from existing TF `data.aws_caller_identity` + role ARN).
- EC2 retrieval: loader `--check-only` on instance → `OPENAI_API_KEY: OK`, `COHERE_API_KEY: OK` (names only, exit 0, first attempt). `.env` never copied/printed/logged/committed at any point.
- T010 queries (instance, loader-injected env, question "Which trading requirements changed?"): first attempts failed at OpenAI embeddings with HTTP 429 "You have no credits remaining" (dense EXIT=1 after SDK retries; hybrid 16x 429 same error) — billing, not AWS/secrets. Operator topped up credits; rerank run then succeeded mid-retry (3x 429 → embeddings 200 → Cohere rerank 200 → chat 200 x2, EXIT=0). Clean re-runs: dense EXIT=0 (1127-line log, 3x 200 OK, 0x 429), hybrid EXIT=0 (1074 lines, 3x 200, 0x 429), hybrid-rerank EXIT=0 (1148 lines, 4x 200 incl. Cohere). All printed cited answers. NOTE: `uv` must be invoked by absolute path on this SSH PATH (`/home/ubuntu/.local/bin/uv`); bare `uv` resolves to missing `/snap/bin/uv`.
- Final `terraform plan`: No changes. fmt/validate clean.
- Still open (unchanged): pre-existing inadvertent on-instance `.env` remains unused/untouched pending operator-directed removal decision; T011/T012 (journal close-out/converge/merge) not in this task.

## 2026-12-18 — Inadvertent on-instance `.env` deleted (local `.env` untouched)

- Operator directed deletion of the instance copy only. Why it existed: the 2026-12-18 Linux litmus rsync transferred `./` without a `.env` exclude, inadvertently including the root `.env` (251 bytes; contents never read/printed/used — disclosed earlier, unused by the Secrets Manager design).
- Action: located exactly one copy (`/mnt/nse-rag-data/work/nse-rag/.env`, search excluded `.venv`), deleted it remotely, re-searched `/mnt/nse-rag-data` + `/home/ubuntu`: 0 `.env` files remain. Local `.env` on the operator machine untouched (verified size/mtime unchanged, stat only).
- Post-delete independence check: `python3 infra/ec2/load_secrets.py --check-only` on the instance still reports both secrets OK, exit 0 — runtime secrets come solely from AWS Secrets Manager via the instance role.

## 2026-12-18 — Converge close-out (T011/T012)

- State-backup note (T011): the local `infra/terraform/terraform.tfstate` (gitignored) is the sole record of the live stack (instance i-034bd6ce22c286f83, data volume vol-0974af37315b240ea, SG, IAM role/profile/inline policy, both secrets). Back it up manually off-machine; losing it means manual import/reconciliation (the inline-policy apply already required one import after an interrupted apply). Never commit state or `terraform.tfvars`.
- F07.2 follow-ups (from T011): (1) public exposure decision — 443/HTTPS + certificate vs SSH-only until then (A002 currently SSH-only ingress); (2) ECR pull permission for the instance role in F008/F07.2 (new inline policy statement, Access Analyzer validation if operator gains `access-analyzer:ValidatePolicy`); (3) Elastic IP vs auto-assigned IP churn on stop/start (A010); (4) bare `uv` not on non-login SSH PATH on the instance — use `/home/ubuntu/.local/bin/uv` or a login shell in runbooks.
- Converge evidence (T012): lineage R001–R006 → P001/A001–A012 → T001–T015 traced in journal; deviations A002 (SSH open, operator override), A003→A011/A012 (IAM/Secrets Manager redesign), A009→A011 (no `.env` on EC2) all recorded. Final gates: `uv run pytest -q` 43 passed locally (35 pre-existing + 8 loader); `uv run ruff check .` fails to spawn (ruff not installed in dev env — pre-existing, unrelated to this change; no JS in repo, pnpm commands N/A); `terraform fmt -check` OK, `validate` OK, `plan` = No changes. On-instance evidence kept separate (litmus 35 passed, parity 36853=36853, three modes EXIT=0) per AGENTS.md. Tracked-file audit: no `.env`/state/tfvars/tfplan in Git.
