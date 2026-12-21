# F08.2 — Public NSE RAG API Access (Requirements)

Source spec: `docs/feat/F08.2-public-nse-rag-api-access.md` (not committed). Copied verbatim below per $plan.

---

# F08.2 — Public NSE RAG API Access

## Objective

Expose the existing NSE RAG API at a stable public IPv4 endpoint over HTTPS,
with Bearer-token authentication and minimal additional AWS infrastructure.
Keep the FastAPI port private to the EC2 host and preserve the existing RAG
data and retrieval behavior.

## Established Context and Dependencies

- F08.1 implemented Bearer authentication on `GET /` and `POST /api/query`.
  Missing, invalid, or unavailable authentication digest fails closed with
  HTTP `401`. `GET /health` remains unauthenticated and reports only health
  status/node count.
- The runtime key is stored in Secrets Manager as `nse-rag/api-key`; the
  SHA-256 digest is stored as `nse-rag/api-key-sha256` and delivered to the
  application as `NSE_RAG_API_KEY_SHA256`. The instance role already has the
  required scoped `nse-rag/*` reads; this feature should not broaden IAM.
- FastAPI listens on `0.0.0.0:8000` inside the container. Docker maps the
  service to host loopback (`127.0.0.1:8000:8000`), which is the intended Caddy
  upstream and currently prevents remote access to port `8000`.
- F08.1 verified all three query modes through an SSH tunnel, confirmed that
  public-IP port `8000` was unreachable, and verified authentication after an
  EC2 reboot. The instance was stopped again after those checks.
- The instance's public IP is auto-assigned and changes after stop/start. An
  Elastic IP would provide the stable endpoint proposed here.
- F08.1's private-peer ingress remains inactive because no NSE Intelligence
  peer security group was available. F08.2 is a separate, explicitly public
  access proposal and must not enable public access to port `8000`.
- A full Terraform plan during F08.1 detected unrelated AMI drift that would
  replace the instance and volume attachment. That replacement was not
  approved or applied; resolve it separately before any broad Terraform apply.

## Requirements

### R001 — Stable public endpoint

- Allocate and associate an AWS Elastic IP with the existing NSE RAG EC2
  instance, subject to approval of the recurring public IPv4 cost.
- Publish the Elastic IP as the stable HTTPS endpoint. No domain registration
  is required for the proposed IP-based certificate approach.
- Reuse the existing EC2, EBS, Docker, and Secrets Manager deployment.
- Document the endpoint and how it is recovered if the instance or association
  changes.

### R002 — HTTPS reverse proxy

- Run Caddy on the EC2 host under systemd and proxy HTTPS requests to the
  existing host-loopback service at `127.0.0.1:8000`.
- Obtain and renew a publicly trusted certificate for the public IP
  automatically. The proposed Let's Encrypt short-lived IP certificate profile
  and Caddy support must be verified against current official documentation
  before implementation; do not assume ordinary domain certificate behavior
  applies to an IP address.
- Redirect token-free HTTP requests to HTTPS. Clients must use the HTTPS URL
  before attaching an Authorization header; the proxy must never forward an
  Authorization header received over HTTP to FastAPI.
- Verify initial issuance, renewal behavior, and service recovery after reboot
  before accepting the public endpoint.
- Keep FastAPI's Docker host mapping on loopback. Do not expose port `8000`
  publicly or bind the host port to all interfaces.

### R003 — Network security

- Permit public inbound TCP `443` for the HTTPS API and TCP `80` only if
  required for certificate validation or HTTP-to-HTTPS redirects. Confirm the
  selected certificate validation method before opening port `80`.
- Do not permit public IPv4 or IPv6 ingress to TCP `8000`.
- Restrict SSH ingress to an explicitly configured trusted operator CIDR. The
  current SSH rule was previously opened to `0.0.0.0/0` by operator override;
  the trusted CIDR is not recorded here and must be supplied before applying a
  restrictive rule. Preserve operator access during the change.
- Preserve necessary outbound connectivity for package retrieval, certificate
  issuance/renewal, Secrets Manager access, and existing provider calls.
- Reuse existing Terraform resources where possible. Do not add a load
  balancer, API Gateway, or certificate-manager dependency.

### R004 — Authentication and API compatibility

- Reuse F08.1 authentication without changing its established behavior:
  `Authorization: Bearer <API_KEY>` is required on `GET /` and
  `POST /api/query`; missing or invalid credentials receive HTTP `401`.
- Fail closed if the configured digest is unavailable. `/health` remains
  unauthenticated and must not expose secrets.
- Never log or expose plaintext keys, digest values, or Authorization header
  values. Ensure proxy access logs do not record credentials.
- Preserve existing endpoints (`GET /`, `POST /api/query`, `GET /health`),
  request/response schemas, citations, supporting passages, and claim
  validation statuses.
- Preserve the `dense`, `hybrid`, and `hybrid-rerank` modes. Do not change
  retrieval, answer-generation behavior, index contents, or persistent data.

### R005 — Reliability and proxy limits

- Configure Caddy to start automatically under systemd; preserve the Docker
  `unless-stopped` behavior and F07.3's EBS mount-before-Docker ordering.
- Configure bounded proxy logs and ensure Authorization headers are excluded
  or redacted. Keep existing application log bounds and secret handling.
- Set explicit request-body limits, connection limits where supported, and
  sensible proxy/read/write timeouts.
- Apply basic request rate limiting at the proxy layer without adding a
  separate managed service. The exact Caddy implementation or module must be
  selected and reviewed; do not assume rate limiting is available in the base
  Caddy build.
- Preserve `/health` for unauthenticated health monitoring.

## Acceptance Criteria

- The public Elastic IP remains stable across EC2 stop/start and serves a
  publicly trusted HTTPS certificate.
- A request from an external network is redirected from HTTP to HTTPS, and
  valid certificate renewal occurs automatically; renewal is exercised before
  production acceptance.
- `GET /` and `POST /api/query` return `401` for missing/invalid keys and
  succeed with a valid key. `GET /health` remains available without a key.
- All three retrieval modes work through HTTPS with existing schemas,
  citations, supporting passages, and claim-validation statuses preserved.
- TCP `8000` is unreachable from public networks; only intended HTTPS ingress
  is public. SSH remains available only from the approved trusted CIDR.
- Proxy and application logs remain bounded and contain no API keys,
  authentication digests, or Authorization header values.
- Request size and timeout limits are active, and the selected rate-limiting
  behavior is demonstrated and documented.
- Caddy and NSE RAG recover after EC2 reboot with the EBS mount ready before
  Docker starts. Automated tests, deployment smoke checks, and external-network
  checks are reported separately.
- Existing EBS data and index remain unchanged.

## Infrastructure Changes

Expected Terraform scope, subject to a reviewed plan:

| Resource | Intended change |
|---|---|
| Existing EC2 | Reuse; no replacement or unrelated AMI update |
| Elastic IP | Allocate and associate with existing instance |
| Existing security group | Add approved HTTPS ingress; optionally HTTP if required; restrict SSH using supplied trusted CIDR |
| TCP 8000 | No public ingress; keep Docker host mapping on loopback |
| EBS and index | No change |
| IAM | No change expected; reuse existing scoped Secrets Manager reads |

Review the complete Terraform plan before any apply. Stop if it proposes
instance/volume replacement or unrelated destructive changes; the F08.1 AMI
drift must be handled as a separate approved change.

## Cost Considerations

- Elastic IP/public IPv4 incurs AWS charges; confirm current regional pricing
  before approval. Do not treat the attached draft's approximate monthly
  figure as a verified bill.
- Let's Encrypt and Caddy are intended to avoid certificate/license charges.
- Caddy runs on the existing EC2 instance; no additional managed proxy service
  is planned.
- Existing EC2, EBS, and external OpenAI/Cohere usage remain separate cost
  components.

## Out of Scope

- OAuth, Cognito, multi-tenant identity, or public frontend.
- NSE Intelligence client implementation or changes to its networking.
- VPC peering, load balancers, API Gateway, Kubernetes, or managed proxy
  services.
- Changes to RAG retrieval, indexing, corpus data, or response semantics.
- Paid certificates or AWS Certificate Manager.

## Open Questions / Approval Gates

- Approve public Internet access to the API over HTTPS and the Elastic IP cost?
- What trusted operator CIDR should replace the existing broad SSH rule, and
  how will administrative access be preserved during the update?
- Verify that the chosen Let's Encrypt IP certificate profile is available
  and supported by the selected Caddy release; what validation ports does it
  require?
- Which Caddy build/configuration will provide rate limiting without an
  unreviewed module or additional service?
- What request-size and timeout values fit the existing query workload?
- How will certificate renewal be verified before production acceptance while
  using a short-lived certificate profile?
- Is the existing Terraform AMI drift resolved separately before the F08.2
  plan is applied?

## Journal Reconciliation

- `docs/010-private-network-access.md` records that F08.1 authentication is
  implemented and live-verified: `/` and `/api/query` require a Bearer key,
  `/health` is unauthenticated, missing digest fails closed, and all three
  modes passed through the SSH tunnel. The secret names and entrypoint delivery
  are established; F08.2 reuses them rather than specifying new auth behavior.
- The same journal records public port `8000` unreachable, private-peer ingress
  inactive pending the NSE Intelligence security group, and the EC2 instance
  stopped after verification. F08.2 therefore keeps the API on the host's
  loopback port and treats public HTTPS as a separate exposure decision.
- `docs/010-private-network-access-plan.md` records an unrelated full-plan AMI
  drift that would replace the instance and volume attachment. This spec
  requires stopping for that drift rather than treating replacement as part of
  public API access.
- `docs/journal.md` describes the original project as a local CLI package and
  does not record public API hosting, IP certificates, Caddy, or public API
  costs. Those are proposals in this spec, not established project facts.
