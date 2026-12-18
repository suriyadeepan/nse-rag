# F07.2 — Containerized Application & Query Service — Requirements

Source spec: `docs/feat/F07.2-containerized-application.md` (local, gitignored). Canonical copy here.

## Objective
Deploy the existing NSE RAG query app as a Dockerized web service on the F007 EC2 instance, reusing the existing pipeline/corpus/index without ingestion or redesign.

## Context (verified 2026-12-18 preflight)
- F007: Ubuntu 24.04 x86_64 EC2 `i-034bd6ce22c286f83` (ap-south-1a, t3.small, RUNNING), 12 GiB gp3 data volume mounted `/mnt/nse-rag-data`; corpus/index under `/mnt/nse-rag-data/work/nse-rag/data/{pdfs,metadata,index}` (index 707M, 36,853 nodes); no on-instance `.env` (verified absent).
- Secrets: `nse-rag/openai-api-key`, `nse-rag/cohere-api-key` in Secrets Manager; host loader `infra/ec2/load_secrets.py` (IMDSv2+SigV4, stdlib). Instance role has one inline policy (secrets read).
- SG ingress: SSH/22 only (operator override). Docker is NOT installed on the instance.
- Operator user `nse_rag_user` currently lacks ECR permissions (`ecr:DescribeRepositories` AccessDenied, verified 2026-12-18). Terraform apply creating ECR / attaching ECR policy may be denied — stop and report, never work around.

## Requirements
- R001 Docker image: `linux/amd64`, Python 3.14, deps via committed `uv.lock` (`uv sync --locked`); reuse `nse_rag` package/pipeline; PDFs/metadata/index OUTSIDE image; no secrets baked in; build+run locally before push.
- R002 ECR: one private repo; extend existing F007 role (inline policy, same pattern as A012) with only ECR authenticate+pull (this repo); immutable versioned tags (commit SHA); EC2 pulls via instance role, no stored AWS keys; document manual build/tag/push/pull; NO automated publish pipeline.
- R003 Data: mount existing EBS `data/{pdfs,metadata,index}` into container; reopen index; never run ingest/embed/rebuild at startup; preserve Chroma/BM25 parity + citations.
- R004 Query API: lightweight FastAPI service; modes `dense|hybrid|hybrid-rerank`, default `hybrid`; preserve candidate/top-k defaults (20/5); return answer, circular IDs, titles/dates, actual PDF page numbers, passages, claim-validation statuses; preserve insufficient-evidence refusal; health endpoint.
- R005 Web UI + access boundary: minimal browser UI (question + mode select; answer/citations/passages/claim statuses); no frontend framework; exposure decision resolved BEFORE any network reachability (see plan A003 — ESCALATE).
- R006 Config/secrets/tooling: `OPENAI_API_KEY` + optional `COHERE_API_KEY` at runtime via the F007 loader path, outside image; no SSM PS, no `.env` copy to EC2; never expose credentials to browser/logs; sequential Cohere rerank pacing preserved; recheck Terraform MCP/AWS MCP/Terraform skill/IAM Policy Validator availability (F007 recorded them unavailable/denied); IAM policy validation blocked-not-passed if still inaccessible.

## Acceptance criteria
Image builds/runs amd64 locally; container starts on Python 3.14 locked env; image pushed to private ECR and pulled by EC2 via instance role; reads existing EBS index; no ingestion at startup; all 3 modes work via API; UI shows citations/passages/claim statuses; insufficient-evidence consistent with CLI; no credentials in image/browser/logs; IAM least-privilege validated or recorded BLOCKED; health endpoint works; exposure follows documented decision.

## Out of scope
Ingestion/corpus updates; index rebuild/embeddings/OCR; new retrieval algorithms; multi-user/auth enterprise; frontend redesign; ECS/EKS/K8s/orchestration; automated publish/deploy pipelines; replacing F007 Secrets Manager integration.

## Principle
Fewest changes. EBS corpus/index are immutable runtime inputs. API/UI thin; retrieval/answer behavior stays in existing `nse_rag`.
