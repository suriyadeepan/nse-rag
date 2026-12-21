# F08.1 — Private Network Access: Journal

- 2026-12-21: Autopilot preflight on main @928860d, clean. Branch feat/private-net recreated (prior branch deleted per operator; its plan-doc commit discarded). Spec re-read: includes R002 Bearer auth + R003 secret readiness (broader than the discarded prior plan, which covered ingress only).
- 2026-12-21: Peer re-verified undiscoverable: sole ap-south-1 instance is nse-rag i-034bd6ce22c286f83 (stopped, vpc-083870d1bb182e228, 172.31.43.79). A002 remains escalated.
- 2026-12-21: Plan docs written; awaiting approval digest (A001, A002, A003, A005, A006).
- 2026-12-21: Operator decisions A001-A006 received (see plan). A002 peer SG pending NSE Intelligence deployment; ingress remains inactive. A006 overrides recommendation: auth applies to `/` too; `/health` unauthenticated (A007).
- 2026-12-21: P001/P002 implemented: Bearer SHA-256-digest auth (hmac.compare_digest, fail-closed when unset) on `/api/query` and `/`; entrypoint optionally fetches `nse-rag/api-key-sha256`. pytest 50 passed. TF: peer_sg_id (default ""), count-gated SG rule (0 by default), private_ip/private_dns outputs, secret_names += api-key, api-key-sha256.
