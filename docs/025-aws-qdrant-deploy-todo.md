# F10.5 TODO
- [x] T001 Preflight: branch, spec decisions, Terraform/compose inspection, version match (1.21.0)
- [x] T002 Terraform changes + fmt/validate + plan saved (STOP: apply approval) — plan: 8 add, 1 change (instance_type in-place), 0 destroy
- [ ] T003 EBS snapshots, seed OpenCode secret, apply (after approval)
- [ ] T004 Mount 8 GiB volume at /qdrant/storage + fstab
- [ ] T005 Qdrant up on EC2; snapshot transfer; verify 12,208 pts / 518 docs / 0 circulars; S3 backup + restore test
- [ ] T006 API verification (queries, filters, citations, HTTPS/Bearer, metrics, reboot)
- [ ] T007 Audit + journal + tests; stop instance; merge
