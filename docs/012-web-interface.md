# F08.3 — NSE RAG Web Interface — Journal

## 2026-12-21 — Planning
- Spec `docs/feat/F08.3-nse-rag-web-interface.md` read; instance verified stopped, EIP `15.207.74.20` associated to `i-0b93de5a61326db4b`.
- Verified `infra/ec2/Caddyfile` is not Terraform-managed (only SG description mentions Caddy) -> no TF apply expected.
- Existing authenticated `/` INDEX_HTML left unchanged per spec R002/R003.
- Decisions A001-A005 recorded in plan. Awaiting group approval + deploy/demo gates.

## 2026-12-21 — Template adopted
- Operator directed: use `templates/template-01.html` as starting point. Verified: self-contained, no external refs, no `innerHTML`/storage, in-memory token, Bearer-only. Recorded as plan A006; `ui.html` will be derived from it.

## 2026-12-21 — Implementation (local)
- `infra/ec2/ui.html` derived from `templates/template-01.html` with 3 adaptations: request field `query`->`question`, passages candidates include `data.references`, source label prefers `circular_id`. Template committed verbatim per operator.
- Caddyfile: `@ui path /ui /ui.html` handle (root `/var/www/nse-rag`, rewrite to `/ui.html`) before catch-all `handle { reverse_proxy 127.0.0.1:8000 }`.
- Tests: `tests/test_web_ui.py` 7 passed; full suite 57 passed.
