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

## 2026-12-21 — Deployment + external verification (real-world, separate from automated tests)
- Started `i-0b93de5a61326db4b`; backed up live Caddyfile to `/etc/caddy/Caddyfile.f082-backup`; `caddy validate` (sudo) passed before install; restarted caddy only. No container/Terraform change.
- External HTTPS: `/ui` 200 text/html 42,536B without token; `/ui.html` 200; `/health` 200 (36,853 nodes); `/` and `/api/query` 401 with no/invalid token; HTTP 308 to HTTPS; external :8000 timed out.
- Valid-token `POST /api/query` (CMTR/123 question): all 3 modes HTTP 200 — hybrid answered w/ refs+claims, dense/hybrid-rerank returned insufficient-evidence (pre-existing mode behavior, API unchanged). Known-good IEX question in hybrid-rerank: 200, 5 references, 7 claims.
- Caddy access log: 0 `Authorization` occurrences. Journal errors only startup EOF/502 while app loaded indexes.
- Automated: `uv run pytest` 57 passed (50 existing + 7 new UI tests).
- Pending: headed-browser demo by operator (T006); instance left running for demo.

## 2026-12-21 — Demo + close-out
- Operator headed-browser demo at `https://15.207.74.20/ui` confirmed working ("works"; operator asked where the API key is — answered: Secrets Manager `nse-rag/api-key`, retrieve via AWS CLI, never printed in chat/logs).
- Converged: README F08.3 paragraph added; PR merged; instance stopped after merge (EIP idle charge remains).

## 2026-12-21 — Theme refresh (template-02 colors only)
- Operator: switch UI theme using `templates/template-02.html`, conservative color-only edits. Applied template-02 color declarations + palette tokens onto existing `ui.html`; layout/spacing/fonts/radii/script/HTML unchanged. Two shorthand leftovers fixed manually (`.card` background -> `var(--surface)`, mode hover -> `var(--accent-primary-soft)`); t1 dark body gradient dropped (t2 body has none). Old-palette remnant scan clean; 57 tests pass. Not yet deployed (instance stopped).

## 2026-12-21 — Retheme deployed + demo respun
- Started instance, deployed rethemed `ui.html` to `/var/www/nse-rag/` (md5 verified local==EC2==served over HTTPS). `/health` 200 after index load (36,853 nodes). Operator confirmed demo working in browser with new light theme. Instance stopped again afterward per operator instruction.

## 2026-12-31 — New /ui look from templates/rag-ui-template.html
- Operator asked: remote `/ui` must look exactly like `templates/rag-ui-template.html`, keep its Sample Response, use real Try questions, remember the bearer token, and hide it when already saved.
- `infra/ec2/ui.html` rebuilt from that template: CSS byte-identical (test-asserted); only JS wiring adapted — request field `question`, real `references` mapped to passages/citations, real claim statuses (Supported/Unsupported/Needs review) mapped to badge classes, `validation_note` + insufficient-evidence pill shown, http(s) source links per passage.
- Try chips replaced with 3 questions verified against the cloud (`eval/f106-demo-questions.md`: Mastek, Acme Solar, AU Small Finance, 2026-11-30).
- Token: remembered in browser `localStorage` (`nse-rag-bearer-token`, operator decision overrides the old never-persist rule); on load a saved token fills the box and hides the token row; clicking the `Token Saved` pill reveals it again; Clear forgets it. Still sent only as a Bearer header to same-origin `/api/query`; never in URL/body/cookie.
- Sample Response kept as in the template (fake preview data, labelled "Sample Preview").
- FastAPI now also serves the same page at `GET /ui` (public shell, no token needed to load); Dockerfile copies `ui.html`; `scripts/f106_1_spin_up.sh` copies it to `/var/www/nse-rag/ui.html` on every spin-up.
- Verified: headless-Chrome smoke (saved token hidden, Sample Response renders answer/claims/passages); `tests/test_web_ui.py` + `tests/test_api.py` pass. Remote deploy: see below.
- Remote deploy verified 2026-12-31: EC2 started, `ui.html` copied to `/var/www/nse-rag/` (md5 local==server==served `https://15.207.74.20/ui`), `/health` ok (35,033 points), real Try question (Mastek 2026-11-30) returned HTTP 200 with 3 references + 6 claims in ~9s. Instance stopped again (EBS kept).
