# F08.2 — Public NSE RAG API Access (Journal)

## 2026-12-21 Preflight / planning
- Autopilot F08.2 started from clean main. Spec: docs/feat/F08.2-public-nse-rag-api-access.md.
- Verified LE IP certs (shortlived, ~6 days, http-01/tls-alpn-01 only) and Caddy support status (caddy#7399); base Caddy lacks rate_limit directive.
- Verified public IPv4 pricing $0.005/hr in-use and idle (~$3.60/mo) via aws.amazon.com/vpc/pricing.
- AMI drift from F08.1 still open: full TF plan must not be applied (replacement). Plan: targeted apply or separate pin.
- No code/infra changes made in planning phase. Awaiting group approval (A001, A004, A007, A010 escalations).

## 2026-12-21 Implementation
- Terraform applied (approved plan above): Elastic IP 15.207.74.20 associated; SG adds 443/80 public, SSH restricted to operator /32. AMI pinned to current AMI to prevent drift-forced replacement (A010).
- Instance started; SSH verified from operator CIDR; container auto-started (unless-stopped), /health 200 node_count=36853 on loopback.
- Rate limiting deferred per A004 (base Caddy has no rate_limit directive).
- Caddy install/config in progress.

- Caddy 2.11.9 installed from the official Cloudsmith apt repo (note: source list is `debian.deb.txt`). Config validated and deployed (`infra/ec2/Caddyfile`).
- First start failed on `/var/log/caddy/access.log` permission (fixed by pre-creating the file owned by `caddy`). Certificate: Let's Encrypt IP cert obtained via http-01 with `profile shortlived` (~6-day validity).
- TLS handshake bug (caddy#7325/#6935 pattern): standard clients (curl/Python, no IP-literal SNI) got `tlsv1 alert internal error` while `openssl s_client -servername <ip>` worked. Fixed with global `default_sni <EIP>` + explicit `https://<EIP>` site block. After fix: https /health 200, / and /api/query 401 unauthenticated, HTTP 308 -> HTTPS (Authorization over HTTP returns 308, never proxied).
- Auth/modes over HTTPS: root valid 200 / invalid 401 (app logs); POST /api/query 200 for dense, hybrid, hybrid-rerank (app log lines; response bodies not captured — exec harness kills >10s client calls, server-side 200s recorded).
- Renewal exercised: backed up cert dir, deleted cert/key/json, restarted Caddy; new LE cert obtained and https /health returned 200 (verified chain via curl default CA).
- Log hygiene: /var/log/caddy/access.log has 0 hits for the API key and 0 `Authorization` strings (filter encoder deletes the header; file 0600 caddy:caddy, 10mb x5 rotation).
- Public :8000 unreachable (connect timeout). SSH from operator CIDR works.
- Reboot recovery verified: EIP unchanged, Caddy active (502 until app ready, then https /health 200 node_count=36853), root 401. Stop/start verified earlier in sequence: EIP stayed associated while stopped, https 200 after start.
- ANOMALY (unresolved): after the stop/start verification, the instance began receiving repeated client-initiated stops (Client.UserInitiatedShutdown) and the Terraform Elastic IP association disappeared from state. Suspected cause: concurrent/replayed background exec sessions racing terraform state (multiple applies). No other actor identified (CloudTrail lookup denied for operator user). Recovery: re-create association with a single clean plan/apply (expect exactly 1 add) once instance settles; do not run concurrent terraform/applies.
- Tests: uv run pytest -q -> 50 passed.
