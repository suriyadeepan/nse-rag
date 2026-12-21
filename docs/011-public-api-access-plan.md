# F08.2 — Public NSE RAG API Access (Plan)

## Scope
Public HTTPS endpoint (Elastic IP) -> Caddy (systemd, host) -> existing loopback Docker/FastAPI. No retrieval/auth-semantics changes, no LB/API-Gateway/ACM, no public 8000. F08.1 peer ingress stays inactive.

## Preflight evidence (2026-12-21)
- main clean at start; EC2 stopped (F08.1 journal); Docker binds 127.0.0.1:8000.
- LE IP certs GA: ~6-day certs, must request `shortlived` profile, only http-01 / tls-alpn-01 (letsencrypt.org/2025/07/01 + /docs/profiles).
- Caddy docs: public ACME for DNS names; IP support via `tls { issuer acme { profile shortlived } }`. GitHub caddy#7399 (closed 2026-04-25): IPv4 http-01 works in stable; tls-alpn IP fix in acmez patch — verify on pinned Caddy 2.11.x at deploy, fallback `disable_tlsalpn_challenge` + port 80.
- Base Caddy has NO `rate_limit` directive (docs 404 / directive list) — plugin or deferral is an escalation (A004).
- Public IPv4: $0.005/hr in-use AND idle (~$3.60/mo, aws.amazon.com/vpc/pricing). Idle EIP on stopped instance still charged — new cost vs auto-assigned IP (released on stop).
- AMI drift (F08.1): full plan proposes instance+attachment replacement. F08.2 must not apply it.

## Decisions
- A001 Public HTTPS+EIP: ESCALATE (cost) — rec: approve, ~$3.60/mo incl. stopped periods.
- A002 Peer SG (F08.1): DECIDED inactive — unchanged.
- A003 Docker bind: DECIDED loopback 127.0.0.1:8000 stays; Caddy is upstream.
- A004 Rate limiting: ESCALATE — rec: defer custom plugin (supply-chain + rebuild burden); auth gates LLM path (401 before provider calls), FastAPI serializes queries. Alternative: mholt/caddy-ratelimit via xcaddy pinned build.
- A005 Auth: DECIDED reuse F08.1 Bearer/SHA-256/401, /health open, fail-closed. No app code change expected.
- A006 Root `/`: DECIDED unchanged (401 without key; browser UI fetch sends no Authorization header — pre-existing F08.1 behaviour, API clients unaffected).
- A007 SSH CIDR: ESCALATE — trusted operator CIDR not recorded; must supply before restricting 0.0.0.0/0. Rec: supply current public IP /32, apply SG change while tunnel/SSH session preserved, verify new SSH before closing old.
- A008 Ports: DECIDED 443 public + 80 public (http-01 fallback + HTTP->HTTPS redirect; redirect drops Authorization — verify). never 8000.
- A009 Limits: DECIDED proposed: request_body max 64KiB (question-only JSON; validate vs workload), proxy read/write timeout 120s (LLM answers slow), Caddy log rotation bounded + no Authorization in logs (custom log format excluding headers).
- A010 AMI drift: ESCALATE — rec: targeted apply only (EIP+SG resources), AMI replacement separate approved change; or pin AMI first. Full plan showing destroy/replace = STOP.

## Implementation steps
- P001 Terraform: `aws_eip` + `aws_eip_association` existing instance; SG: split HTTPS(443)/HTTP(80) ingress as standalone rules (avoid inline churn), SSH CIDR variable `ssh_ingress_cidr` (A007-gated). Outputs: elastic_ip, https_endpoint. `terraform fmt/validate/plan`; STOP if plan includes instance/volume destroy/replace beyond targeted scope.
- P002 EC2/Caddy: install Caddy 2.11.x pinned from official repo, systemd unit, Caddyfile: `<EIP> { tls { issuer acme { profile shortlived } } request_body { max_size 64KiB } reverse_proxy 127.0.0.1:8000 }`, global timeouts, log format w/o headers, auto-HTTPS redirect. HTTP->HTTPS must not forward Authorization (Caddy redirects before proxy; verify with curl -H Authorization on http://).
- P003 Deploy: start EC2, install/configure Caddy (no .env copy, no secret printing), verify cert issuance (openssl s_client / curl -v https), renewal: force renew (`caddy reload` after `caddy trust`? use ACME re-order via deleting cert in staging test or short-circuit: document exercised renewal by forced re-obtain on staging CA first, then prod re-obtain).
- P004 Verify external: https /health 200 no key; / + /api/query 401 missing/bad, 200 valid; all 3 modes; http redirects; public :8000 unreachable; logs contain no key material; reboot -> EBS mount -> Docker -> Caddy recovery; EIP stable across stop/start; SSH from approved CIDR only.
- P005 Docs/journal: README endpoint section (no secrets), runbook (stop/start, cert renewal check, recovery), journal/TODO close-out. Stop instance after verification unless told otherwise.

## Compatibility matrix
- Runtime x86_64 Ubuntu 24.04 EC2: VERIFIED (F07/F08.1). amd64 image unchanged: VERIFIED.
- Caddy amd64 package + systemd ordering vs /mnt mount (Docker only needs mount; Caddy needs only loopback upstream up eventually): ASSUMED, verified at reboot test.
- LE IP profile on Caddy 2.11.x: ASSUMED from caddy#7399, verified at issuance (P003).

## Risks
- EIP idle charge while stopped; 6-day cert needs ct log/renewal monitoring (Caddy auto-renews; verify).
- SSH lockout if CIDR wrong -> mitigated A007 sequence.
- UI root page unusable without header support (pre-existing, A006).
- Rate-limit absence -> A004.

## Operator approvals (2026-12-21)
- A001 approved (~$3.60/mo EIP incl. idle). A004 rate limiting deferred (no plugin build).
- A007 operator CIDR supplied (recorded only in gitignored tfvars) and applied.
- A010: pin AMI to state AMI ami-07a348a62693d5f3f (most_recent=false, image-id filter) + SG description unchanged + associate_public_ip_address=false, so the plan is replacement-free. Full plan before apply: 2 add (EIP, association), 1 change (SG ingress), 0 destroy. Applied 2026-12-21; EIP 15.207.74.20. tfstate backup: ~/nse-rag-backups/terraform.tfstate.2026-12-21-f082-preapply.
