# F07.3 (009) — Runtime, Operations & Cost Optimisation — TODO

Canonical status source. Check `git status` before each top-level task.

- [x] T001 P001/R001 systemd mount-ordering drop-in for docker.service (on EC2, reversible) — acceptance: `systemctl cat docker` shows RequiresMountsFor=/mnt/nse-rag-data; docker enabled+active.
- [x] T002 P002/R003 recreate container with bounded logs (max-size=10m,max-file=5), same image/mounts/user/127.0.0.1:8000 — acceptance: inspect log config present; health ok 36853; 3 modes sample query ok; no secret-like log lines. [depends T001]
- [x] T003 P003/R001 process-failure recovery: docker kill -> auto-restart — acceptance: container back Up unaided, health ok. [depends T002]
- [x] T004 P004/R002 manual EBS snapshot + restore test (temp volume attach, verify, detach/delete temp) — acceptance: snapshot id recorded; restored volume index files verified (chroma.sqlite3, nodes.jsonl); temp volume deleted; live data untouched. ESCALATE A004 approval required.
- [x] T005 P005/R001,R002,R004 live stop/start test — acceptance: instance stopped (data volume intact), started, new IP recorded, mount present, container auto-Up, health ok, sample query ok. ESCALATE A005 approval required. [depends T002,T003]
- [x] T006 P006+P007/R004,R005 cost + IAM-validator/tooling recheck — acceptance: exact outputs recorded; costs per component recorded or BLOCKED with exact AccessDenied; validator result recorded BLOCKED if unavailable (never claimed passed).
- [x] T007 P008/R002 tfstate off-machine backup (option approved at gate) — acceptance: copy outside repo, checksum recorded, `git status` clean of it.
- [x] T008 P009/R001-R005 README ops runbook + journal evidence; terraform fmt/validate/plan (expect No changes); uv run pytest — acceptance: commands/results in journal; converge ready.
