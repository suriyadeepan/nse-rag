# F08.1 — Private Network Access: TODO

Canonical status only.

- [x] A001-A003, A005, A006 decisions received 2026-12-21 (activation gated on peer deployment; A002 pending)
- [x] P001 Bearer auth + tests (50 passed)
- [x] P002 Entrypoint optional digest secret
- [x] P003 Terraform peer_sg_id var + SG rule (count-gated) + private outputs + api-key secret containers; fmt/validate/plan
- [ ] P003a Seed api-key + digest values out-of-band (never printed/committed)
- [ ] TF apply for secret containers only if plan is additive-only (0 destroy/replace); ingress activation apply deferred until A002 verified
- [ ] P004 Live verification on EC2 (start, tunnel, 3 modes, reboot survival, stop again)
- [ ] P005 Docs, pytest, converge, merge
