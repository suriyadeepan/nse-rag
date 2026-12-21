# F08.1 — Private Network Access: TODO

Canonical status only.

- [ ] A001-A003, A005, A006 approval (peer SG, bind, digest delivery) — AWAITING_APPROVAL
- [ ] P001 Bearer auth + tests
- [ ] P002 Entrypoint optional digest secret
- [ ] P003 Terraform peer_sg_id var + SG rule (count-gated) + private outputs; fmt/validate/plan
- [ ] P003a TF apply (explicit approval required; only when activating ingress)
- [ ] P005a Digest secret create/seed (explicit approval required, A005)
- [ ] P004 Live verification on EC2 (start, tunnel, 3 modes, reboot survival, stop again)
- [ ] P005 Docs, pytest, converge, merge
