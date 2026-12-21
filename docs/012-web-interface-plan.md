# F08.3 — NSE RAG Web Interface — Plan

## Scope / approach
- **P001** Start from `templates/template-01.html` (42,467 bytes; verified self-contained: no external URLs, no `innerHTML`, no storage APIs, token only as Bearer header, `textContent` rendering) and place the adapted page at `infra/ec2/ui.html` (inline CSS/JS, no deps) implementing R001/R002/R004. Token held in a JS in-memory variable bound to a `type=password` input (`autocomplete=off`); sent only as Bearer header to same-origin `/api/query`. All API content rendered via `createElement`/`textContent` (no `innerHTML` for API data).
- **P002** Update `infra/ec2/Caddyfile`: add `handle /ui*` block (root `/var/www/nse-rag`, `try_files` to `ui.html`, `file_server`) *before* the existing `reverse_proxy`; otherwise unchanged (IP cert `default_sni`, timeouts, body limit, filtered logs). Validate with `caddy validate` on EC2 before restart.
- **P003** Tests: add unit tests asserting shipped `ui.html` has no `localStorage/sessionStorage/document.cookie`, no `innerHTML` for API content, token only in Authorization header construction, no external URLs; assert Caddyfile `/ui` handle precedes proxy and proxy/8000 isolation unchanged. Run `uv run pytest`.
- **P004** Deploy (gated): start instance, `scp` `ui.html` -> `/var/www/nse-rag/ui.html` and Caddyfile -> `/etc/caddy/Caddyfile`, `caddy validate`, `systemctl restart caddy`. No container rebuild, no Terraform, no `.env` transfer.
- **P005** Verify (gated): external HTTPS — `/ui` 200 without token, `/health` 200, `/`+`/api/query` 401 without token, valid/missing/invalid token via curl through HTTPS, all 3 modes (server-log verified), :8000 unreachable externally, logs free of token. Hosted browser demo gate next.
- **P006** Headed-browser demo by operator (UI-heavy gate) -> fix bugs with regression tests if reported.
- **P007** Converge/merge: journal + README endpoint note, PR `--merge`, stop instance after merge unless operator says leave running.

## Decisions (via $decide)
- A001 DECIDED: Caddy-served static file (spec R003/architecture), not a FastAPI route — avoids container rebuild/repush and keeps page load unauthenticated exactly as specified.
- A002 DECIDED: in-memory-only token (spec R002); no persistence mechanism of any kind.
- A003 DECIDED: `textContent` DOM construction only (spec R004); stricter than existing authenticated `/` page, which is left unchanged (spec: preserve `/`).
- A004 DECIDED: no Terraform change — Caddyfile verified not TF-managed; deploy is file copy + caddy restart. If `terraform plan` ever becomes necessary, stop for approval.
- A006 DECIDED (operator): `templates/template-01.html` is the starting point for the UI — use its layout/styles/script as the base for `infra/ec2/ui.html`, adapting only as needed for R001-R004 (template already matches: masked in-memory token, same-origin `/api/query`, safe DOM rendering).
- A005 DECIDED: no rate limiting (spec out-of-scope; F08.2 deferred).

## Compatibility
- Browser: modern evergreen, no build step — VERIFIED by demo gate. Caddy 2.11.9 `handle`/`try_files`/`file_server` — VERIFIED on EC2 via `caddy validate` + live fetch.
- No Python/runtime/architecture change; amd64 image untouched.

## Risks
- Caddyfile edit could break HTTPS routing -> `caddy validate` before restart, keep backup of live Caddyfile on EC2, verify all routes after.
- Short-lived IP cert (~6d) may renew/expire while instance stopped -> Caddy renews on startup; verify cert dates live, do not force extra issuance.
- Token accidentally logged -> Authorization already filtered in Caddy access log (F08.2); UI adds no logging.
