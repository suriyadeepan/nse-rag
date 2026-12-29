# F10.5 Requirements — AWS Qdrant Deployment & F10.4 Data Push

Spec: `docs/feat/F10.5-aws-qdrant-deploy.md` (FINAL, approved 2026-12-29).
Journal basis: `docs/021`–`docs/024`, `docs/aws-incremental-embeddings-context.md`.

## Goal
Run the F10.4 collection (518 docs, 12,208 points, `f104_chunks_768`) in
Qdrant on the existing AWS EC2, reachable through the existing NSE-RAG
API, with verified retrieval and original-source citations.

## Decisions (all resolved)
- A001: reuse EC2, `t3.small` → `t3.medium` (4 GiB). No replacement.
- A002: dedicated 40 GiB gp3 volume for Qdrant at `/qdrant/storage`;
  root volume untouched.
- A003: transfer by one verified Qdrant snapshot (143 MB local data);
  scroll-rebuild batches only as fallback if snapshot preflight fails.
- A004: Qdrant private only; port 6333 never public.
- A005: OpenCode Go key into Secrets Manager (`nse-rag/opencode-api-key`).
- A006: instance runs for deployment/tests/verification, then stopped;
  spun up only on operator request.

## Hard rules
- F10.4 data only. **Zero original F001 circulars on AWS** (prove
  `legacy_circular_id` points = 0). No PDFs/HTML uploaded.
  No re-embedding. Existing F001/production data untouched.
- EBS snapshot before infra change. Terraform plan reviewed before
  apply; apply needs explicit human approval (project gate).
- Secrets only in Secrets Manager; `.env` never copied to EC2.
- Backups/snapshots in S3, outside the Qdrant data volume.
- Local versions match AWS target: Qdrant 1.21.0 both sides (verified).
- Resize `t3.small`→`t3.medium` preserves instance id, EIP, IAM, SGs,
  root + existing 12 GiB data volumes.
