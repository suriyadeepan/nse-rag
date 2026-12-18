# F07.3 (009) - Runtime, Operations & Cost Optimisation - Journal

## 2026-12-18 PREFLIGHT (autopilot plan stage)
- Read AGENTS.md/.current/F07.3 spec. main was clean+merged F07.2 (87e1a1d, PR#5).
- Live: i-034bd6ce22c286f83 t3.small running, IP 65.2.183.133; vol-0974af37315b240ea 12GiB in-use; fstab UUID mount defaults,nofail; docker enabled; container unless-stopped, RW index mount, 127.0.0.1:8000; log opts EMPTY=unbounded (R003 gap); no mount-ordering drop-in (R001 gap); describe-snapshots=[] (R002 gap).
- aws ce get-cost-and-usage -> AccessDeniedException ce:GetCostAndUsage (operator lacks ce:). access-analyzer CLI service name invalid here (validate-policy not invocable this way; recheck via correct service/TF tools in T006, never claim passed).
- Branch feat/runtime-ops cut. Awaiting group plan approval (A003-A006 escalations in plan).
- terraform fmt -check OK; validate OK; plan: No changes (detailed-exitcode 0). accessanalyzer validate-policy (correct service name) -> AccessDeniedException access-analyzer:ValidatePolicy, recorded BLOCKED.
- $analyze: lineage R001-R005 -> P001-P009 -> T001-T008 complete, no orphans. No UI change => no headed demo gate; SSH-tunnel live checks instead.

## 2026-12-18 IMPLEMENTATION (approved A003-A006)
- T001 DONE: systemd drop-in /etc/systemd/system/docker.service.d/nse-rag-mount.conf RequiresMountsFor=/mnt/nse-rag-data; daemon-reload; systemctl cat docker confirms.
- T002 DONE: container recreated same image 46aa97fa..., user 1000:1000, RW index mount, 127.0.0.1:8000, plus --log-opt max-size=10m --log-opt max-file=5 (50MiB cap). inspect confirms. Health ok 36853. Sample question (India Energy Exchange bans): dense parsed insufficient=False refs=3 claims=5; hybrid+hybrid-rerank POSTs 200 (4x POST /api/query 200 total incl. hybrid re-run). Log scan grep -ciE sk-|api_key|secret = 0.
- T003 DONE with nuance: docker kill (API) -> Exited 137, NOT auto-restarted (daemon treats kill as manual stop under unless-stopped). True process crash simulated by SIGKILL to container PID1 host PID -> container auto-restarted (Up 5s). Runbook must warn: dont expect docker kill to restart; use docker restart.
- T007 DONE (done early, independent): tfstate copied to ~/nse-rag-backups/terraform.tfstate.2026-12-18-f073 chmod 600, dir 700; sha256 e43ee9e8... matches source; git status clean of it.
- T006 partial: pricing:GetProducts also AccessDenied for operator (in addition to ce:GetCostAndUsage). Costs will be recorded as formulas/estimates + BLOCKED actuals.

## 2026-12-18 T004/T005/T006/T008
- T004 DONE: snapshot snap-00ce8cf7c301f91a5 (12GiB, tags nse-rag-f073-backup/Feature=F07.3) completed ~4min. Temp volume vol-052894a5a0c0b5e8e from snapshot attached at /dev/sdg (/dev/sdf reported in-use despite lsblk free — used sdg), mounted ro at /mnt/restore-test: work/nse-rag/data/index contains chroma.sqlite3 (419M), nodes.jsonl, collection dir. Unmounted, detached, temp volume DELETED (NotFound verified); snapshot retained; live mount untouched.
- T005 DONE: stop-instances -> stopped (data volume intact while stopped) -> start -> running with NEW public IP 13.233.63.118 (was 65.2.183.133). Post-boot: mountpoint present, docker enabled, container auto-Up (mount drop-in ordering in effect), health ok node_count=36853, post-restart hybrid sample query POST 200 (docker log POST count 4->5). Instance left RUNNING.
- T006 DONE/BLOCKED-items: ce:GetCostAndUsage AccessDenied; pricing:GetProducts AccessDenied; accessanalyzer validate-policy AccessDenied access-analyzer:ValidatePolicy. No policies changed this feature. Cost components + formulas recorded in README ops section; actuals BLOCKED (never invented). Terraform MCP/AWS MCP unavailable in this harness (unsupported call) — Terraform CLI + AWS CLI used instead.
- Rename: user directed F009 -> F07.3 everywhere. Spec title + F07.1 local spec reference renamed (gitignored inputs); 009 docs contain no F009/F008 feature labels (filenames keep 009- prefix per convention; historical F008->F07.2 rename record in 008 journal retained as history).
- T008 DONE: README Runtime operations (F07.3) runbook added; stale read-only-mount line corrected to read-write; docker run example gained log opts.
- TF gates: fmt -check OK, validate OK, pytest 48 passed. terraform plan detailed-exitcode=2 ONLY from aws_instance public_ip/public_dns drift after approved stop/start test (65.2.183.133 -> 13.233.63.118); no resource add/destroy/replace. No terraform apply run (A008: no TF changes in this feature); IP drift refreshes on next approved apply.

## 2026-12-18 CONVERGE CLOSE-OUT
- Lineage R001-R005 -> P001-P009 -> T001-T008 verified against live evidence (not just TODO checks).
- CONVERGED with caveats: (1) actual per-component AWS costs BLOCKED — ce:GetCostAndUsage + pricing:GetProducts denied for operator; formulas/components recorded, actuals never invented. (2) IAM Policy Validator BLOCKED — access-analyzer:ValidatePolicy denied; no IAM policy was added/changed in this feature (A008), so nothing unvalidated shipped. (3) hybrid/hybrid-rerank post-change evidence is server-side HTTP 200 (log POST count) with dense client-parsed (insufficient=False, refs=3, claims=5); harness backgrounding ate client stdout for hybrid re-runs.
- Gates: uv run pytest 48 passed; terraform fmt -check/validate OK; plan = outputs-only IP drift, no infra change, no apply.
- No UI change => no headed demo required (autopilot gate N/A, tunnel/live checks used). F07.3 rename F009->F07.3 complete in tracked 009 docs (filenames keep 009- prefix).
