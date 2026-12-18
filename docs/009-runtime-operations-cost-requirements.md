# F07.3 (009) — Runtime, Operations & Cost Optimisation — Requirements

Source spec: `docs/feat/F07.3-runtime-operations-cost.md` (gitignored local input, not committed). Feature renamed F008->F07.2 convention: this group feature is F07.3, docs prefix 009. Live-evidence baseline (2026-12-18 preflight): instance i-034bd6ce22c286f83 t3.small running, vol-0974af37315b240ea 12GiB in-use, fstab mount present, docker enabled, container unless-stopped on 127.0.0.1:8000, docker log config EMPTY (unbounded), no EBS snapshots exist, ce:GetCostAndUsage denied, access-analyzer validate-policy unavailable/denied.

## Objective

Run the deployed NSE RAG service reliably while minimizing recurring AWS and operational costs. Keep operations appropriate for a single-instance, fixed-corpus application.

## Established runtime context

- F07.2 deployed the immutable ECR image to the F007 Ubuntu 24.04 x86_64 EC2 instance. Docker is enabled at boot; the container runs with `--restart unless-stopped`.
- The application binds to `127.0.0.1:8000`. Operators access it through an SSH tunnel; the public HTTPS/access-protection decision remains deferred. F007's SSH ingress is open to `0.0.0.0/0` by explicit operator override.
- The existing 12 GiB encrypted gp3 EBS data volume is mounted at `/mnt/nse-rag-data`; the index is at `/mnt/nse-rag-data/work/nse-rag/data/index`. The volume was verified to survive EC2 restart, and the deployed container reads the existing index with a read-write mount because Chroma SQLite cannot open it read-only. Application retrieval does not ingest or rebuild the index.
- The service obtains provider credentials through the F007 Secrets Manager loader; container logs were checked and contained no secret-like lines. The instance role also has the F07.2 ECR pull permissions.
- The EC2 instance uses an auto-assigned public IP that can change on stop/start. Terraform state is local and is the sole record of the live stack; back it up off-machine.
- F07.2 verified all three query modes on EC2 and confirmed the service through an SSH tunnel. The answer pipeline can be nondeterministic for literal-ID evidence, consistent with CLI behavior; dense retrieval has the existing exact-ID weakness documented in F002.

## Scope

- Automatic application startup and basic health checks.
- Persistent data across EC2 restarts.
- Simple logs and manual backups.
- Manual instance start/stop and cost visibility.
- Minimal IAM permissions for runtime operations.

## Requirements

### R001 — Service lifecycle

- Start Docker automatically after EC2 reboot and run the application container with Docker's `unless-stopped` restart policy, as established by F07.2. Do not add a separate systemd service unless an operational need requires it.
- Ensure startup is compatible with the F007 EBS mount at `/mnt/nse-rag-data`; document and verify the mount-before-container dependency so the service cannot silently start against an empty or incorrect data path.
- Provide documented commands to inspect container/service status, view logs and restart the container.
- Preserve the private `127.0.0.1:8000` bind and SSH-tunnel access unless a separate approved exposure decision changes it. Document that the EC2 public IP can change after stop/start.

### R002 — Persistence and recovery

- Keep PDFs, metadata and the Chroma/BM25 index on EBS, not in the container's writable layer.
- Verify data remains available after container recreation and EC2 stop/start.
- Mount the Chroma index read-write to accommodate Chroma SQLite's current open behavior; the application must not ingest or rebuild the index during startup or query handling.
- Support manual EBS snapshots as the backup mechanism.
- Document the basic restore procedure from an EBS snapshot.
- No automated backup schedule is required initially.

### R003 — Logs and health

- Use the F07.2 `/health` endpoint for basic service checks.
- Keep application logs bounded to prevent unbounded disk usage.
- Preserve the established behavior of keeping provider credentials out of container logs.
- Prefer local log rotation; use CloudWatch Logs only if it provides clear operational value.
- If CloudWatch Logs is enabled, define retention and restrict the instance role to writing to the required log group/streams.
- Do not add dashboards, tracing or an elaborate monitoring stack.

### R004 — Cost controls

- Allow the EC2 instance to be stopped when the service is not needed and started manually when required.
- Keep EBS data persistent while EC2 is stopped.
- Avoid Kubernetes, ECS, EKS, RDS, NAT Gateway, load balancers, autoscaling and managed vector databases.
- No GPU or continuously running ingestion worker.
- Track EC2 compute, EBS, public IPv4, snapshots and external OpenAI/Cohere API usage separately.
- Keep the existing 12 GiB data volume; F07.2 recorded that the operator rejected shrinking it because EBS volumes cannot be shrunk in place.
- Evaluate `t4g.small` only after a separate Linux ARM compatibility test; F07.2's local ARM smoke does not establish EC2 ARM compatibility. Do not make ARM migration a prerequisite for launch.

### R005 — AWS tooling and IAM governance

- Use the AWS `aws-core` plugin for current AWS operations guidance covering EC2 start/stop, EBS snapshots, CloudWatch Logs, SSM and cost visibility, where available.
- Use the Terraform skill when changing infrastructure definitions, IAM permissions, log groups or retention settings. Do not use Terraform as a substitute for routine manual start/stop operations.
- Use the Terraform MCP Server to inspect current resources and state before proposing infrastructure changes, where supported.
- Use the IAM Policy Validator to validate any instance-role or operator policies added/changed for logging or infrastructure operations.
- F07.2 recorded that Terraform MCP/AWS MCP and the IAM Policy Validator were unavailable, and `access-analyzer:ValidatePolicy` was denied for the operator identity. Recheck availability before implementation; if validation tools remain inaccessible, use official AWS documentation and Terraform CLI checks, and record policy validation as blocked rather than passed.
- Keep permissions least-privilege; do not grant the application instance broad EC2, IAM or billing administration permissions. Preserve the existing narrowly scoped Secrets Manager reads and ECR pull access.

## Acceptance criteria

- Docker and the application container start automatically after an EC2 reboot, after the EBS data volume is mounted.
- Application can be inspected, stopped and restarted using documented commands.
- EBS data survives EC2 stop/start and container recreation.
- Service recovers after an application-process failure.
- Logs remain bounded and contain no provider credentials; CloudWatch retention is configured if CloudWatch is enabled.
- A manual EBS snapshot can be created and restored successfully.
- EC2 can be stopped without deleting persistent application data.
- IAM policies are validated and limited to required actions/resources; if validation mechanisms remain inaccessible, validation is marked blocked, not passed.
- Actual AWS costs are recorded by component after deployment.
- Operator instructions account for SSH-tunnel-only access and public IP changes after stop/start.

## Out of scope

- High availability, autoscaling or multi-instance deployment.
- Automated disaster recovery or cross-region replication.
- Scheduled backups, advanced monitoring or alerting.
- Usage analytics, billing dashboards or cost-allocation automation.
- ARM migration before the x86_64 deployment is validated.
- Broad administrative permissions on the application instance.

## Implementation principle

Prefer simple AWS primitives and manual operations over additional managed services. Keep the instance stopped when not in use, preserve application data on EBS, and measure actual costs and resource usage before increasing instance or storage sizes. Preserve F07.2's private loopback bind and Docker-managed restart behavior unless a separately reviewed operational change is required.
