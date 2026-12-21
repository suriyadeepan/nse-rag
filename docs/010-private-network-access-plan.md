# F08.1 — Private Network Access: Plan

Branch: `feat/private-net` (recreated after prior branch closed 2026-12-21; README commit moved to main as 928860d).

## Decisions

DECIDED:
- A004 Endpoint: peer consumes private DNS derived from TF outputs (`private_ip`/`private_dns` outputs to be added); IP/DNS re-derived if address changes. Evidence: R001, outputs.tf has only public_ip/public_dns today.
- A007 `/health` unauthenticated: preserves F07.2/F07.3 health checks; exposes only status/node_count, no secrets. Evidence: decide fail-closed tiebreaker does not require auth on a non-sensitive liveness probe; R002 leaves contract to implementation.
- A008 Auth unset behaviour: fail closed. If no digest is configured, `/api/query` returns 401 (never silently open). Local/UI use must supply digest env var in tests/dev. Evidence: R002 "require a Bearer API key"; decide tiebreaker fail-closed. (Operator may override at approval.)

ESCALATE (resolved by operator 2026-12-21):
- A001 APPROVED in principle: target VPC-private access; do NOT activate inter-service connectivity until NSE Intelligence is deployed.
- A002 PENDING peer deployment: no peer ingress rule until its actual SG ID and VPC are verified. TF rule stays count=0 (peer_sg_id default "").
- A003 DECIDED: private-IP-only bind `172.31.43.79:8000` on activation; SSH tunnel preserved; never public 8000. Until activation the live container keeps the loopback bind.
- A005 DECIDED: 256-bit CSPRNG Bearer key; plaintext in Secrets Manager (`nse-rag/api-key`, future client access), SHA-256 digest in `nse-rag/api-key-sha256` retrieved at runtime by entrypoint; constant-time compare; 401 missing/invalid; curl-tested via SSH tunnel; never logged. Secret containers added via TF `secret_names`; values seeded out-of-band, never in Git/state.
- A006 DECIDED (overrides plan recommendation): auth applies to `/` as well (401 without valid key); `/` implementation unchanged, no UI changes. `/health` remains unauthenticated (A007).

## Plan items

- P001 Auth (R002/R004): `create_app(api_key_sha256=...)` param + env `NSE_RAG_API_KEY_SHA256`; FastAPI dependency on POST /api/query only: parse `Authorization: Bearer <k>`, sha256 hex, `hmac.compare_digest`, else 401. No retrieval changes. Tests: valid/missing/invalid/unset-digest, health+UI unaffected, key never echoed. Update test_api fixtures to pass a digest.
- P002 Secrets entrypoint (R003): add `nse-rag/api-key-sha256` -> `NSE_RAG_API_KEY_SHA256` as OPTIONAL in load_secrets.py (missing = warn, app fails closed per A008). No TF/IAM change in P002. Document proposed secret (A005 gated separately before seeding).
- P003 Terraform (R001/R005): `variable peer_sg_id` default `""`; standalone `aws_security_group_rule` tcp/8000 `count = peer_sg_id != "" ? 1 : 0` attached to existing SG, source = peer SG only; outputs `private_ip`, `private_dns`. fmt/validate/plan; expected with default: outputs only, 0 add/destroy. Apply only with explicit approval (and only meaningful once A002 supplied).
- P004 Live verification (separate from pytest): start instance (new public IP expected), rebuild/push image only if code changed (immutable tag), recreate container: default loopback bind first (SSH tunnel + auth + 3 modes + citations), then A003 bind only if A001+A002 approved. Negative public-8000 check. Reboot-survival check. Stop instance again after (A006 prior decision retained unless operator says otherwise). Private-path claim BLOCKED without peer workload.
- P005 Docs/close-out: README private-endpoint section, journal, TODO status; uv run pytest green; converge; merge via PR --merge.

## Compatibility risks

- Auth breaking UI/SSH-tunnel local use: mitigated by A008 explicit fail-closed + docs; tests updated.
- Digest secret absent on EC2 = all queries 401: mitigated by `--check-only` loader reporting names only; seed step gated (A005).
- SG rule additive only; no replacement expected. Any destroy/replace in plan = stop.
- Instance currently STOPPED; start/stop churns public IP (re-read via tf output).
