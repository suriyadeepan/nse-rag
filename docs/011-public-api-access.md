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

## 2026-12-21 Recovery (operator-approved, safeguards 1-10)
- No terraform CLI process running (only MCP-server containers matched pgrep); stale state lock from the killed apply already removed.
- Snapshot snap-00c5b82853bc9140f of vol-0974af37315b240ea taken and completed before instance work.
- Pinned AMI ami-07a348a62693d5f3f verified: available, x86_64, ubuntu-noble-24.04-amd64-server-20261211.
- Evidence on termination (partial): Terraform state/AWS show the old instance i-034bd6ce22c286f83 terminated (Client.UserInitiatedShutdown) and a replacement i-0b93de5a61326db4b launched 2026-12-21T12:21:59Z with the data volume attached and EIP associated, matching the window of the backgrounded/killed `terraform apply` (state lock timestamp 12:19:19Z). Actor beyond that apply is NOT proven; CloudTrail lookup is denied for the operator user.
- Recovery plan initially proposed replacing i-0b93... again (associate_public_ip_address state=true vs config=false) — stopped per safeguard 7. Aligned config to state (associate_public_ip_address=true); re-plan was outputs-only (0 add/change/destroy), applied to save outputs. No resources replaced; EBS volume, EIP 15.207.74.20, secrets, ECR, SG preserved.
- New instance private IP 172.31.44.22. Index on EBS intact (36853 nodes).
- Reinstalled on the fresh root volume: docker.io (+ systemd RequiresMountsFor EBS drop-in), uv as ubuntu user (setup script initially failed as root — fixed), container run params identical to F07/F08.1 (image nse-rag:b96a93c, loopback bind, unless-stopped), Caddy 2.11.9 from official repo with repo Caddyfile (default_sni fix included).
- Verified after recovery: https /health 200 (new LE cert), root/query 401 unauthenticated, HTTP 308, public :8000 unreachable, dense/hybrid/hybrid-rerank POST 200 (app logs), access log 0 key/Authorization hits, reboot -> Caddy up (502 while app loads) -> https /health 200, root 401.
- Instance stopped after verification (resting state); EIP remains allocated/associated and charged idle.
- Follow-up (separate): identify why the backgrounded apply replaced the instance; avoid backgrounding terraform apply in this harness (run plan-file applies only, they finish <10s; long applies must be broken into steps).
