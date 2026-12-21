# F08.1 — Private Network Access: TODO

Canonical status only.

- [x] A001-A003, A005, A006 decisions received 2026-12-21 (activation gated on peer deployment; A002 pending)
- [x] P001 Bearer auth + tests (50 passed)
- [x] P002 Entrypoint optional digest secret
- [x] P003 Terraform peer_sg_id var + SG rule (count-gated) + private outputs + api-key secret containers; fmt/validate/plan
- [x] P003a Secret containers created (targeted apply 2/0/0) + api-key/digest seeded out-of-band (never printed/committed)
- [x] TF full apply NOT run: AMI drift forces replacement (follow-up); ingress activation deferred until A002 verified
- [ ] FOLLOW-UP: pin AMI data source or plan instance replacement separately (approved change); peer ingress activation when NSE Intelligence deployed (A001/A002)
- [x] P004 Live verification on EC2 (auth matrix + 3 modes via tunnel, public-8000 negative, reboot survival, stopped again); peer private-path BLOCKED (no peer workload)
- [x] P005 Docs (README auth/private activation), pytest 50 passed
