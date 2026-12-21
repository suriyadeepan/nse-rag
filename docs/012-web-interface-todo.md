# F08.3 — NSE RAG Web Interface — TODO

- [x] T001 (P001,R001/R002/R004) Create `infra/ec2/ui.html` from `templates/template-01.html` (A006) (in-memory token, safe DOM rendering, loading/error states)
- [x] T002 (P003) Add static-safety + Caddyfile routing tests; `uv run pytest` green
- [x] T003 (P002,R003) Update `infra/ec2/Caddyfile` with `/ui` static handle before proxy
- [x] T004 (P004) DEPLOY GATE: start instance, deploy ui.html+Caddyfile, validate, restart caddy
- [x] T005 (P005) Verify externally: /ui, /health, 401/200 auth, 3 modes, :8000 isolation, log scan
- [ ] T006 (P006) Headed-browser demo confirmed by operator
- [ ] T007 (P007) Journal/README update, commit/push, PR merge, stop instance
