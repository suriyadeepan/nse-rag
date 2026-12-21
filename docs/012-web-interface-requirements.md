# F08.3 — NSE RAG Web Interface — Requirements

Source spec: `docs/feat/F08.3-nse-rag-web-interface.md` (not committed).

## Requirements
- **R001 Browser interface**: single-page UI at `https://15.207.74.20/ui`; page loads without a token; masked token input, multiline query, mode selector (`dense|hybrid|hybrid-rerank`), submit, loading indicator, answer/citations/passages/claim statuses, clear error states; prevent duplicate submits, restore form on completion/failure.
- **R002 Auth/token handling**: token sent only as `Authorization: Bearer <TOKEN>` on same-origin HTTPS `POST /api/query`; never in URL/body/storage/logs; page-memory only, cleared on reload/close; no persisted history. Server auth unchanged (`/api/query`+`/` Bearer fail-closed, `/health` open).
- **R003 Routing/delivery**: existing Caddy serves static UI at `/ui`, proxies `/api/query` to `127.0.0.1:8000`; container/Docker mapping unchanged; no public 8000, no new listener/service/AWS/IAM/DB/third-party assets; preserve `/`, `/health`, redirects, cert renewal, logging, systemd.
- **R004 Safe rendering**: API text rendered as text / safe DOM only; no `innerHTML` injection of untrusted content; no third-party scripts/styles/fonts/analytics; no retrieval/schema changes.

## Acceptance criteria
- `/ui` loads over existing HTTPS without a token; token masked, memory-only, absent from URL/storage/logs.
- Valid token queries; missing/invalid -> clear auth error, API enforcement intact.
- All 3 modes queryable; answer, citations, passages, claim statuses displayed correctly.
- Loading/auth/API/network states distinct and recoverable.
- No injection path; same-origin only; existing endpoints, :8000 isolation, certs, RAG intact.
- Verify in a real browser externally; report automated, deployment, browser checks separately.

## Out of scope
Registration/OAuth, token persistence/history, DB, retrieval/schema/auth-model changes, Nginx/new AWS/IAM/listener, rate limiting.

## Constraints
- No Terraform apply expected (Caddyfile is repo-managed, deployed manually in F08.2 — verified: no TF resource manages it).
- Instance `i-0b93de5a61326db4b` stopped, EIP `15.207.74.20` associated (verified 2026-12-21). Starting incurs compute charges; recheck before deploy, stop after unless approved otherwise.
- Preserve reboot recovery, mount ordering, bounded logs, IP-cert/`default_sni` config. No concurrent/backgrounded Terraform.

## Operator addition (2026-12-21)
- Use `templates/template-01.html` as the starting point for the UI implementation (plan A006).
