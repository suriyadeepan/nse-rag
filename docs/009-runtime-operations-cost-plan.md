# F07.3 (009) — Runtime, Operations & Cost Optimisation — Plan

## Baseline evidence (preflight, 2026-12-18)
- Instance `i-034bd6ce22c286f83` t3.small RUNNING, public IP auto-assigned (65.2.183.133 at preflight; changes on stop/start).
- EBS `vol-0974af37315b240ea` 12GiB gp3 encrypted, mounted `/mnt/nse-rag-data` via fstab UUID entry (`defaults,nofail`); index at `.../work/nse-rag/data/index`, 3.5G/12G used.
- Docker enabled at boot; container `nse-rag` `--restart unless-stopped`, `--user 1000:1000`, RW index bind mount, `127.0.0.1:8000` only. LogConfig json-file with NO max-size/max-file => unbounded (gap vs R003).
- No systemd mount-ordering guarantee for docker.service (gap vs R001: nothing prevents container start against unmounted/empty path if mount fails; `nofail` makes this silent).
- No EBS snapshots exist (gap vs R002 manual backup). Operator `ce:GetCostAndUsage` DENIED (exact error in journal); IAM Policy Validator unavailable (F07.2 recorded; recheck in T006).
- Terraform: expect NO changes for this feature (manual ops per R005; no CloudWatch/IAM broadening). Any TF diff => stop for approval.

## Decisions ($decide)
- A001 DECIDED: local bounded Docker logs, no CloudWatch — spec R003 prefers local rotation; fewest deps. Set `--log-opt max-size=10m --log-opt max-file=5` (50MiB cap) on container recreation. CloudWatch only if later clear value shown (out of scope).
- A002 DECIDED: enforce mount-before-container with systemd drop-in on docker.service: `RequiresMountsFor=/mnt/nse-rag-data` (fail-closed: docker won't start until mount present; overrides silent-empty-path risk of fstab `nofail`). On-instance file, reversible, no TF.
- A003 ESCALATE: container recreation to apply log opts + drop-in reload = brief service restart (seconds). Approved via plan gate.
- A004 ESCALATE: snapshot create + restore test: create snapshot of data volume, create TEMP volume from it, attach to instance as extra device, verify index files read-only, detach + delete TEMP volume (snapshot retained). Small cost (~12GiB snapshot). No TF.
- A005 ESCALATE: live stop/start test (stop instance, confirm stopped+billing compute paused, start, record NEW public IP, verify mount/container auto-start/health/sample query all 3 modes). Proves R001/R002 acceptance. Instance left RUNNING after (operator may stop again).
- A006 ESCALATE: tfstate off-machine backup location. Options: (1) copy to local dir outside repo `~/nse-rag-backups/` (recommended now; zero AWS change) (2) new S3 bucket via Terraform (needs separate approval, cost). Default: (1).
- A007 DECIDED: cost tracking manual. `ce:` denied for operator => record component estimates + exact denial, mark actual-cost acceptance BLOCKED-not-passed if still denied at implementation (never invent actuals). Track: EC2 hrs, EBS 12GiB, public IPv4, snapshot GB-mo, API usage separately.
- A008 DECIDED: no Terraform/IAM changes expected; instance role unchanged (secrets `nse-rag/*` read + ECR pull only). IAM Validator recheck; if unavailable record BLOCKED.

## Plan items
- P001 (R001) Service lifecycle: add docker.service systemd drop-in RequiresMountsFor mount; daemon-reload; verify `systemctl cat docker` + simulated ordering (`systemd-analyze`?). Document status/logs/restart commands. Preserve 127.0.0.1 bind + tunnel-only access, IP-change note.
- P002 (R003) Bounded logs: recreate container with log opts (same image tag, same mounts/user/port/env), verify health+modes, verify `docker inspect` log config, verify no secret-like lines in logs.
- P003 (R001/R002) Process-failure recovery: `docker kill` container, verify unless-stopped auto-restart, health ok.
- P004 (R002) Manual snapshot + restore test per A004; document restore procedure (snapshot -> volume -> attach/mount, or replace volume steps) in README ops section.
- P005 (R001/R002/R004) Stop/start live test per A005; verify data intact (node count 36853), container auto-started after mount verified.
- P006 (R004/R005) Cost record: recheck ce:GetCostAndUsage; record per-component costs/estimates or BLOCKED with exact error in journal + README ops table.
- P007 (R005) IAM/tooling recheck: access-analyzer validate-policy, Terraform MCP/AWS MCP availability; record results; NO policy changes => validation BLOCKED not passed.
- P008 (R002/context) tfstate backup off-machine per A006 approved option (local copy outside repo; verify checksum, confirm not in Git).
- P009 (R001-R005) Docs: README "Runtime operations (F07.3)" runbook: start/stop instance, IP re-read (`terraform output -raw public_ip` / aws ec2 describe), tunnel command, health/modes checks, container restart/logs, snapshot+restore, cost table, failure modes. Journal evidence per step.

## Architecture compatibility
- CPU/OS: unchanged x86_64 Ubuntu 24.04, t3.small. VERIFIED live.
- ARM/t4g: out of scope (R004), not a prerequisite.
- No new services/deps; Docker log opts + systemd drop-in only. VERIFIED mechanisms (docker json-file rotation, RequiresMountsFor systemd semantics).
- Data: EBS only, index never in image layer. Unchanged.

## Risks
- Stop/start changes public IP (documented; SSH uses re-read IP). Brief downtime during container recreation + manual stop/start.
- Snapshot restore attach: use unused device name (e.g. /dev/sdf), mount read-only via temp mountpoint, never mount over live data path.
- tfstate copy contains infra metadata: keep outside repo, chmod 600.

## Validation
- `uv run pytest` (no code change expected; regression baseline 48 passed)
- `terraform fmt -check`, `validate`, `plan` expecting No changes (record exact output)
- Live: health 36853 nodes, all 3 modes sample query, log-config inspect, mountpoint+docker ordering, snapshot IDs, stop/start state transitions.
- No headed demo (no UI change); SSH-tunnel check only.
