# F08.1 — Private Network Access: Requirements

Source spec: `docs/feat/F08.1-rag-private-access-readiness.md` (not committed).

## Requirements

- R001 Configurable private networking: keep in-container `0.0.0.0:8000`; Docker host bind configurable, loopback default until exposure approved; prefer private-IP bind as defence in depth; never public `8000`; private IP `172.31.43.79` / DNS `ip-172-31-43-79.ap-south-1.compute.internal` are preflight values only, endpoint derived from TF outputs.
- R002 API authentication: Bearer key on query requests, `401` missing/invalid; 256-bit CSPRNG key; validate via configured SHA-256 digest with constant-time compare; key/digest never in source/image/Git/logs/responses; `/health` contract defined; no NSE Intelligence auth work required.
- R003 Secret readiness: values outside image/Git/source; reuse Secrets Manager entrypoint where suitable (currently provider creds only); document proposed secret name/format + exact read perms; no peer secrets or role broadening before separate approval.
- R004 Compatibility: query endpoint/schemas, all 3 modes, citations/claims preserved; auth must not alter retrieval/answers beyond rejecting unauthenticated requests; restart policy, EBS mount ordering, bounded logs, provider secrets preserved.
- R005 Future peer ingress: `peer_sg_id` parameterised with no permissive default; tcp/8000 rule inactive until (a) loopback-replacement approval AND (b) verified peer SG/VPC/region; then peer-SG-only, never `0.0.0.0/0`/`::/0`; reuse existing SG additively; no peering/NAT/LB/API-GW/public DNS/TLS.

## Acceptance criteria

Valid key accepted; missing/invalid `401`; no credentials in logs; 3 modes/schemas/citations unchanged; default SSH-tunnel deployment intact (loopback bind, no public 8000); private endpoint/bind/peer params documented, ingress inactive until gates met; reboot recovery retains F07.3 properties (live-verified separately); tests/CI green; private path never claimed verified without a peer workload; no destructive infra changes.
