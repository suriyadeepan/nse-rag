# F10.5 TODO
- [x] T001 Preflight: branch, spec decisions, Terraform/compose inspection, version match (1.21.0)
- [x] T002 Terraform changes + fmt/validate + plan saved (STOP: apply approval) — plan: 8 add, 1 change (instance_type in-place), 0 destroy
- [x] T003 EBS snapshots (root snap-0362f1944e6c339ed, data snap-0710db41509d67fd9), seed OpenCode secret, apply (t3.medium, volume attached /dev/sdg, SG ssh cidr updated to current IP)
- [x] T004 Mount volume at /qdrant/storage + fstab (later grown 8→40 GiB per operator)
- [x] T005 Qdrant up on EC2; snapshot transfer; verify 12,208 pts / 518 docs / 0 circulars; S3 backup + restore test
- [x] T006 API verification (queries, filters, citations, HTTPS/Bearer, metrics, reboot)
- [x] T007 Audit + journal + tests; stop instance; merge
- [x] T008 UI demo reusing F08.3/docs-012 ui.html via loopback demo app (1897a0c image, Caddy proxy swap + restore); operator manually runs browser demo and confirms happy (final acceptance gate); only then teardown + stop instance
