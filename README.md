# NSE Circular RAG

![NSE RAG web interface at https://15.207.74.20/ui](images/web-ui.png)

![](images/screencast.gif)

A RAG tool to search downloaded exchange circular PDF/metadata collection with dense or hybrid retrieval and generating answers with inspectable PDF citations. The collection is not guaranteed to contain only NSE circulars.
Read my [comprehensive blog](https://suriyadeepan.github.io/2026-11-27-building-nse-circular-intelligence-assistant/) on this.

> **☁️ Now running completely on AWS.** The deployed nse-rag service no longer runs offline on a local machine. It runs end-to-end on AWS (ap-south-1): an immutable Docker image in Amazon ECR, a single EC2 instance (t3.small, Ubuntu 24.04) serving the FastAPI app, the Chroma/BM25 index and corpus on a persistent EBS volume, and OpenAI/Cohere credentials fetched at startup from AWS Secrets Manager by the instance role — `.env` never leaves the operator's machine and is never copied to EC2. The container binds to `127.0.0.1:8000` only; Caddy on the same instance terminates HTTPS on a stable Elastic IP (`15.207.74.20`) with a publicly trusted Let's Encrypt IP certificate and proxies to the container — port 8000 is never public. Access is either the browser UI at `https://15.207.74.20/ui` or the Bearer-authenticated API (`/api/query`, `/health`; 401 without a valid key; key in Secrets Manager `nse-rag/api-key`), with SSH still restricted to the operator's IP. See [Containerized service on EC2](#containerized-service-on-ec2) and [Runtime operations (F07.3)](#runtime-operations-f073) below. (The local CLI in this README remains for development, ingestion and evaluation.)

## Architecture

![](images/ingestion-pipeline.png)

PyMuPDF extracts PDF text page by page, and LlamaIndex's `SentenceSplitter` creates page-aware chunks. OpenAI `text-embedding-3-small` creates embeddings stored in a local Chroma index; matching chunk text is retained locally so the query CLI can also build the BM25 retriever. Hybrid mode combines dense and BM25 rankings with Reciprocal Rank Fusion (RRF). `hybrid-rerank` sends the fused candidates to Cohere Rerank v5 Fast. GPT-4.1-mini answers from retrieved passages and checks answer claims against their cited passages. Chroma and BM25 data stay under `data/index/`; there is no OCR or hosted vector database.

Indexed metadata can include `circular_id`, `title`, `date`, `category`, `source`, and `pdf_path`. IDs and titles are also included in searchable text; citations use the actual PDF page number extracted by PyMuPDF. Metadata is descriptive and does not prove PDF identity. Its `page` field is an archive listing page and is not used as a PDF citation. Missing or unusable PDFs may be skipped.

## Requirements

- Python 3.14 and [`uv`](https://docs.astral.sh/uv/)
- Existing files under `data/pdfs/*.pdf` and `data/metadata/*.json`
- An OpenAI API key for embedding and answer generation
- A Cohere trial/API key only when using `hybrid-rerank`

Corpus PDFs and metadata are local inputs and are not downloaded by these commands. Chroma vectors and BM25 node data are stored locally under `data/index/`. PDF text is sent to OpenAI for embeddings; retrieved candidate passages are sent to Cohere only in `hybrid-rerank` mode. Keep Cohere queries sequential and within your account's rate limits.

## Setup

```bash
uv sync
cp -n .env.example .env
```

Edit `.env` and set `OPENAI_API_KEY`. Set `COHERE_API_KEY` to enable reranking. Keep `.env` private; it is ignored by Git. Commands below load it through `uv`.

On EC2 (F007), `.env` is **never** copied to the instance. Secrets live in AWS Secrets Manager as `nse-rag/openai-api-key` and `nse-rag/cohere-api-key`, readable only by the instance role (`secretsmanager:GetSecretValue` on `nse-rag/*`). Run commands through the startup loader, which injects them as environment variables without logging or persisting values: `python3 infra/ec2/load_secrets.py -- uv run nse-rag query "..." --mode hybrid` (add `--check-only` for a names-only smoke check). See `docs/007-aws-infrastructure-plan.md` (R006/A011).

If your corpus is not already present, use the existing downloader separately. It obtains listing/detail information from `exchangecirculars.com` and may extract PDFs from ZIP responses. RAG ingestion itself uses only local files.

## Build the full local index

```bash
uv run --env-file .env nse-rag ingest
```

This processes all sorted `data/pdfs/*.pdf` files, matches per-document JSON metadata under `data/metadata/`, and builds a fresh local Chroma collection plus its matching BM25 corpus. The command reports PDFs found, metadata records loaded, documents indexed/skipped and chunks indexed. Re-running `ingest` replaces the collection and `data/index/nodes.jsonl`; incremental or resumable ingestion is not implemented.

Optional input/output paths and embedding batch size:

```bash
uv run --env-file .env nse-rag ingest \
  --pdf-dir data/pdfs \
  --metadata-dir data/metadata \
  --index-dir data/index \
  --batch-size 128
```

## Ask questions

```bash
uv run --env-file .env nse-rag query "What changed in circular NSE/CMTR/123?" --mode dense
uv run --env-file .env nse-rag query "Which trading requirements changed?" --mode hybrid
uv run --env-file .env nse-rag query "Which trading requirements changed?" --mode hybrid-rerank
```

![](images/retrieval-pipeline.png)

Modes are `dense`, `hybrid` (local BM25 + dense retrieval with reciprocal rank fusion), and `hybrid-rerank` (hybrid followed by one Cohere rerank request). All use the same defaults: 20 candidates and 5 final passages. Adjust them with `--candidate-top-k` and `--top-k`; the candidate limit must be at least the result limit. No metadata filters are available: applying them consistently to both dense and BM25 retrieval before fusion would require additional custom behavior.

Answers use GPT-4.1-mini and display cited circular IDs, actual 1-based PDF page numbers, and supporting passages. The CLI also checks answer claims against their cited sources and labels each **Supported**, **Unsupported**, or **Needs review**. If a check fails or source mapping is incomplete, it defaults to **Needs review**; claim splitting and source mapping can be approximate, so labels are an aid rather than a guarantee. The linked source passages remain visible for inspection. If retrieved evidence is insufficient or cannot be cited, the CLI says so rather than guessing. The listing metadata `page` field is never used as a PDF page citation.

## Evaluation and benchmark

Run the saved 24-query retrieval comparison or the smaller latency/cost benchmark against the existing local index:

```bash
uv run --env-file .env python scripts/evaluate_rag.py
uv run --env-file .env python scripts/benchmark_performance.py
```

The evaluator runs 24 source-verified queries through all three modes with 20 candidates and top 5; Cohere requests are sequential and paced. The performance script uses 10 representative queries, one warm-up and three measured repetitions per mode. It also samples five GPT-4.1-mini answers for token usage and cost. Both scripts reuse `data/index`; neither ingests or rebuilds it.

The full F001 ingestion run found 7,614 PDFs and 7,612 per-document metadata JSON files; ingestion loaded 7,611 metadata records, indexed 7,591 documents and skipped 23, producing 36,853 chunks in about 11 minutes 47 seconds. Textless/unusable PDFs account for skips observed in that run. The metadata-file discovery count and ingestion-loaded count describe separate checks.

## Retrieval evaluation

We compared dense, hybrid (BM25 + dense with reciprocal rank fusion), and hybrid with Cohere reranking on the persisted full index: 7,591 PDFs and 36,853 chunks. F002 used the same 24 source-verified queries and retrieval limits (20 candidates, top 5) for each mode. Scores are document-level; duplicate chunks from one circular count once. F003 measured latency separately using 10 representative queries (2 exact-ID, 4 keyword/phrase, 4 semantic), with one warm-up and three measured repetitions per query/mode.

| Metric | Dense | Hybrid | Hybrid + Rerank |
|---|---:|---:|---:|
| Recall@5 | 0.4375 | 0.7083 | 0.7292 |
| MRR | 0.4063 | 0.5708 | 0.7153 |
| Supported answers (sample) | 3/3 | 3/3 | 3/3 |
| Retrieval latency — average (F003) | 0.769 s | 0.698 s | 1.464 s |
| Retrieval latency — p50 (F003) | 0.516 s | 0.521 s | 1.275 s |
| Approx. query cost | ~$0.0000004* | ~$0.0000004* | ~$0.0000004*; Cohere unavailable |

Nine GPT-4.1-mini answers (three per mode) were manually checked against cited passages; all nine were supported. The separate F003 answer sample used hybrid retrieval: five answers averaged 1.863 s and cost $0.0032728 total (about $0.000655 per sampled answer, or $0.000656 including one estimated query embedding). The `~$0.0000004` table estimates are query-embedding cost only, not account usage; Cohere usage was unavailable. F001's one-time full-corpus embedding cost remains an approximately $0.24 estimate and was not incurred again. OpenAI prices were checked on 2026-11-26.

Reranking improved the overall scores, though semantic-query Recall@5 fell to 0.5000, below dense and hybrid (both 0.6667). The 24-query set contains six source-verified queries of each type: exact ID, keyword/phrase, semantic and multi-circular. Expected IDs were checked against indexed PDFs and relevant page text.

The F003 sample of five GPT-4.1-mini answers used 7,270 input and 228 output tokens, with an estimated $0.0032728 total answer cost ($0.000655 per sampled answer). Query embedding is estimated at about $0.0000004 per query. Cohere usage and rerank cost were unavailable, so rerank cost is not included. The one-time F001 corpus embedding estimate was about $0.24 and was not incurred again for these evaluations.

See the [F002 evaluation report](eval/report.md) for query-type breakdowns and answer evidence; [ranked results](eval/results.json) contain per-query IDs and metrics. See the [F003 performance report](eval/performance-report.md), [raw measurements](eval/performance-results.json), and [failure analysis](eval/failure-analysis.md) for benchmark details, costs and limitations. F004's [claim validation review](eval/claim-validation.md) and [citation integrity spot-check](eval/citation-check.md) record how claim labels and citations were manually examined. Automated claim checks are approximate aids, not guarantees; inspect the linked evidence.

## Development checks

```bash
uv run pytest
```

The test suite uses mock embeddings, answer models and rerankers; it does not make paid API calls. Full-corpus embedding and live API validation are separate checks.

## Releases

After tested changes are merged into the intended release branch (normally `main`), create and push a new version tag:

```bash
git tag v0.1.0
git push origin v0.1.0
```

Confirm the GitHub Actions workflow succeeds and the GitHub Release contains the package files built from `dist/`. Use a new version tag for every release; do not move or overwrite an existing release tag.

## Containerized service on EC2

The image (`Dockerfile`, `linux/amd64`, Python 3.14, locked via `uv.lock`) contains no corpus, index or secrets. At runtime the existing EBS index is mounted read-write (Chroma SQLite cannot open it read-only; the app only reads) and credentials are fetched from AWS Secrets Manager by the instance role through `infra/ec2/load_secrets.py` (see `infra/ec2/container_entrypoint.py`); `.env` never goes to EC2.

```bash
# operator machine: build, tag with the immutable commit SHA, push to ECR
docker buildx build --platform linux/amd64 -t nse-rag:<git-sha> --load .
aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin <account>.dkr.ecr.ap-south-1.amazonaws.com
docker tag nse-rag:<git-sha> <account>.dkr.ecr.ap-south-1.amazonaws.com/nse-rag:<git-sha>
docker push <account>.dkr.ecr.ap-south-1.amazonaws.com/nse-rag:<git-sha>

# EC2 (Docker via apt `docker.io`; no stored AWS keys — the instance role
# pulls ECR and the container entrypoint fetches Secrets Manager values
# via IMDSv2; Terraform sets http_put_response_hop_limit=2 for containers).
# `uvx --from awscli` supplies the AWS CLI where none is installed:
sudo apt-get update && sudo apt-get install -y docker.io
sudo systemctl enable --now docker
/home/ubuntu/.local/bin/uvx --from awscli aws ecr get-login-password --region ap-south-1 | sudo docker login --username AWS --password-stdin <account>.dkr.ecr.ap-south-1.amazonaws.com
sudo docker pull <account>.dkr.ecr.ap-south-1.amazonaws.com/nse-rag:<git-sha>
# --user must match the EBS file owner (ubuntu 1000:1000): Chroma's SQLite
# opens the index read-write, so a read-only mount or foreign uid fails
# with InternalError. The app only reads; it never ingests at startup.
sudo docker run -d --name nse-rag --restart unless-stopped --user 1000:1000 \
  --log-opt max-size=10m --log-opt max-file=5 -p 127.0.0.1:8000:8000 \
  -e NSE_INDEX_DIR=/app/data/index \
  -v /mnt/nse-rag-data/work/nse-rag/data/index:/app/data/index \
  <account>.dkr.ecr.ap-south-1.amazonaws.com/nse-rag:<git-sha>
```

Exposure: the container still binds to `127.0.0.1:8000` on the instance only (F08.1 A003); since F08.2 a Caddy reverse proxy (systemd, `infra/ec2/Caddyfile`) on the same host publishes it over HTTPS at the stable Elastic IP endpoint below. Port 8000 is never publicly exposed. The SSH tunnel (`ssh -L 8000:127.0.0.1:8000 ...`) still works for local access. On future VPC-private activation (F08.1: peer SG verified + approved) the bind becomes the instance private IP only (`<private-ip>:8000`) with a peer-security-group ingress rule (`peer_sg_id` Terraform variable, empty = inactive); `private_ip`/`private_dns` outputs give the peer endpoint.

**API authentication (F08.1).** `POST /api/query` and `GET /` require `Authorization: Bearer <key>`; missing/invalid keys get HTTP 401, and with no digest configured the API fails closed. `/health` stays unauthenticated. The 256-bit key lives in Secrets Manager as `nse-rag/api-key` (plaintext, for client distribution — operator retrieves it via `aws secretsmanager get-secret-value --secret-id nse-rag/api-key --query SecretString --output text`); the server only ever fetches the SHA-256 digest `nse-rag/api-key-sha256` at container startup through the existing entrypoint and compares digests in constant time. Neither value is in Git, the image, or logs. Example: `curl -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' -d '{"question":"...","mode":"hybrid"}' http://127.0.0.1:8000/api/query` (through the tunnel).

**Public HTTPS API (F08.2).** `https://15.207.74.20` (Elastic IP; `terraform output https_endpoint` in `infra/terraform`). Caddy (systemd `caddy.service`, config `/etc/caddy/Caddyfile`, source `infra/ec2/Caddyfile`) obtains a publicly trusted Let's Encrypt IP certificate (`shortlived` profile, ~6-day validity, auto-renewed; ports 80+443 public in the security group, 8000 never public) and proxies to `127.0.0.1:8000`. HTTP redirects to HTTPS and never forwards an `Authorization` header over HTTP. Request bodies are capped at 64KiB, proxy timeouts are 120s, and access logs are bounded with the `Authorization` header filtered out. Authentication is unchanged: Bearer key required on `/` and `/api/query` (401 otherwise), `/health` unauthenticated. Rate limiting is deferred (A004 — base Caddy has no rate-limit directive; auth gates the LLM path). Recovery: `sudo systemctl restart caddy`; logs `sudo journalctl -u caddy` and `/var/log/caddy/access.log`. Verified 2026-12-21: issuance, forced re-obtainment (renewal path), reboot recovery, EIP stability across stop/start, all three retrieval modes over HTTPS.

**Web interface (F08.3).** `https://15.207.74.20/ui` — self-contained static page (source `infra/ec2/ui.html`, derived from `templates/template-01.html`) served by Caddy from `/var/www/nse-rag/`; loads without a token. Paste the Bearer key (Secrets Manager `nse-rag/api-key`) into the masked field — it is held only in page memory and sent solely as the `Authorization` header to same-origin `/api/query`; never stored in URL/body/browser storage. All API content is rendered as text (no `innerHTML`); no third-party assets. Container, port-8000 loopback binding and auth are unchanged. Deploy: copy `infra/ec2/ui.html` + `infra/ec2/Caddyfile` to the instance, `sudo caddy validate`, `sudo systemctl restart caddy` (backup kept at `/etc/caddy/Caddyfile.f082-backup`).

## Runtime operations (F07.3)

Single-instance operations. No Kubernetes/ECS/RDS/NAT/load balancer; no CloudWatch (local bounded logs); no automated backups (manual EBS snapshots).

**Start/stop (cost control).** Stop the instance when not needed — EC2 compute billing pauses, the 12 GiB EBS data volume persists and keeps billing small storage:

```bash
aws ec2 stop-instances --instance-ids i-0b93de5a61326db4b --region ap-south-1
aws ec2 start-instances --instance-ids i-0b93de5a61326db4b --region ap-south-1
# F08.2: the Elastic IP is stable across stop/start (terraform output elastic_ip);
# it is charged ~$0.005/hr in-use AND idle, even while the instance is stopped.
```

**Access.** Public HTTPS via Caddy (F08.2) or SSH tunnel (container binds `127.0.0.1:8000`).

```bash
ssh -i ~/.ssh/id_ed25519_nse_aws -L 18001:127.0.0.1:8000 ubuntu@<public-ip>
curl http://127.0.0.1:18001/health   # {"status":"ok","node_count":36853}
```

**Boot behaviour.** `docker.service` is enabled and has a systemd drop-in (`/etc/systemd/system/docker.service.d/nse-rag-mount.conf`, `RequiresMountsFor=/mnt/nse-rag-data`) so Docker waits for the EBS mount; the container uses `--restart unless-stopped`. Verified by a real stop/start on 2026-12-18 (new IP `13.233.63.118`, mount present, container auto-Up, health ok). Note: `docker kill` does **not** auto-restart under `unless-stopped` (daemon treats it as a manual stop); an actual process crash does restart. Use `docker restart` to restart deliberately.

**Inspect / logs / restart.**

```bash
sudo docker ps                                   # container status
sudo docker logs -f --tail 100 nse-rag           # logs (bounded: 10m x 5 files)
sudo docker restart nse-rag                      # deliberate restart
mountpoint /mnt/nse-rag-data                     # data volume must be mounted
```

**Manual backup (EBS snapshot) and restore test.**

```bash
aws ec2 create-snapshot --volume-id vol-0974af37315b240ea --region ap-south-1   --description "nse-rag manual backup YYYY-MM-DD"
aws ec2 wait snapshot-completed --snapshot-ids <snap-id> --region ap-south-1
# Restore = create a volume from the snapshot in the instance AZ, attach it
# (/dev/sdg; /dev/sdf was already in use on this instance), mount READ-ONLY at a
# scratch mountpoint (never over /mnt/nse-rag-data), verify data/index, then
# unmount, detach and delete the temporary volume. Verified 2026-12-18 with
# snap-00ce8cf7c301f91a5 (chroma.sqlite3 + nodes.jsonl intact).
```

**Costs (track separately; actuals BLOCKED for this operator).** `ce:GetCostAndUsage` and `pricing:GetProducts` are denied for `nse_rag_user`, so per-component actuals could not be read from AWS APIs at F07.3 close-out — check the AWS Billing console. Components: EC2 t3.small hours while running (stopped = no compute charge), 12 GiB gp3 EBS (bills while stopped), auto-assigned public IPv4 while running, EBS snapshot GB-month, and OpenAI/Cohere API usage by query mode. IAM Policy Validator (`access-analyzer:ValidatePolicy`) is likewise denied for the operator; policies were left unchanged and validation is recorded BLOCKED, not passed. Terraform state has an off-machine copy at `~/nse-rag-backups/` (chmod 600) — keep it backed up; it is the sole record of the live stack.
