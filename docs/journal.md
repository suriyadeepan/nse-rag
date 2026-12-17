# Project Journal — NSE Circular RAG

Consolidated, durable summary of features, issues, architecture, and infrastructure
for this repository. Per-feature journals remain the canonical detailed record
(`docs/001-nse-rag.md`, `docs/002-rag-evaluation-benchmarking.md`,
`docs/003-performance-cost-failure-analysis.md`, `docs/004-poc-quality-checks.md`,
`docs/005-documentation-engineering-blog.md`, `docs/006-github-actions-ci-cd.md`);
task status lives only in each `docs/00x-<feature>-todo.md`. This file summarises
history and important notes — it does not duplicate task status.

**Status snapshot:** F001–F005 complete and merged. F006 (GitHub Actions CI/CD)
merged via PR #3 (merge commit `b1b9dc1`); its implementation is verified, but the
real `v*` tag-release run remains open as T005 in
`docs/006-github-actions-ci-cd-todo.md` (see Issues).

## What this is

A local CLI RAG tool over a downloaded exchange-circular PDF/metadata collection.
It answers questions in three retrieval modes (`dense`, `hybrid`, `hybrid-rerank`)
with inspectable citations (circular ID + actual PDF page + passage), an
"insufficient evidence" refusal instead of guessing, and per-claim validation
labels. There is no hosted/app deployment; the product is a local Python package
(`nse-rag` console script, `src/nse_rag/`).

---

## Architecture

### Components

| Module | Responsibility |
|---|---|
| `scripts/fetch_nse_circulars.py` | Downloader (separate from RAG): listing/detail pages from `exchangecirculars.com`, metadata JSON, PDFs (incl. ZIP extraction), 2s download spacing |
| `src/nse_rag/ingest.py` | Sorted PDF discovery; per-file metadata matching (exact stored path → circular-ID/metadata-stem → filename-stem fallback); PyMuPDF page-by-page text extraction; LlamaIndex `SentenceSplitter` (500 tokens / 50 overlap); page-aware `TextNode`s with whitelisted metadata |
| `src/nse_rag/index_store.py` | Fresh local Chroma collection + persisted `nodes.jsonl`; batched embedding insert (default 128); reopen reconstructs BM25 from `nodes.jsonl` and **verifies Chroma↔BM25 node-ID parity**, failing if they differ |
| `src/nse_rag/retrieval.py` | `dense` (Chroma), `hybrid` (Chroma+BM25 via `QueryFusionRetriever` RRF), `hybrid-rerank` (+ Cohere `rerank-v5.0-fast` on fused candidates only); shared defaults 20 candidates → top 5 |
| `src/nse_rag/answer.py` | GPT-4.1-mini answers from retrieved passages only; `[S#]` citations; `INSUFFICIENT_EVIDENCE` when unsupported; F004 claim validator (strict-JSON, fail-closed to **Needs review**) |
| `src/nse_rag/cli.py` | `nse-rag ingest` / `nse-rag query` entry points; prints answer + cited passages + claim labels |
| `scripts/evaluate_rag.py` | F002 evaluator: 24 labelled queries × 3 modes, Recall@5/MRR, inventory guard (36,853 nodes / 7,591 PDFs) before any provider call |
| `scripts/benchmark_performance.py` | F003 latency/cost benchmark (warm-up + 3 measured per query/mode, serial rerank pacing) |

### Data flow

```text
exchangecirculars.com ──(fetch_nse_circulars.py)──▶ data/pdfs/*.pdf + data/metadata/*.json
                                                          │
nse-rag ingest ──▶ ingest.py (PyMuPDF per-page, SentenceSplitter)
                                                          │ chunks + metadata
                              index_store.py ──▶ OpenAI text-embedding-3-small
                                                          │
                              data/index/ (Chroma collection + nodes.jsonl for BM25)
                                                          │
nse-rag query ──▶ retrieval.py ──▶ answer.py (GPT-4.1-mini) ──▶ CLI citations + claim labels
                   dense | hybrid (RRF) | hybrid-rerank (Cohere)
```

### Key design decisions / invariants

- **Actual PDF page, never listing page.** Citations use the 1-based page number
  from PyMuPDF extraction (`page_number`). The metadata `page` field is an archive
  listing page and must never be presented as a PDF citation.
- **Metadata is descriptive, not identity proof.** IDs/titles are embedded in
  searchable text, but PDF identity validity was only spot-checked, not audited.
- **Fresh-collection ingestion.** Re-running `ingest` replaces the Chroma
  collection and `nodes.jsonl`; there is no incremental/resumable ingestion.
- **Index parity check.** Reopen compares the full `nodes.jsonl` ID set against
  Chroma IDs (paged reads) and fails closed on mismatch.
- **No metadata filters.** A shared pre-fusion filter for both Chroma-dense and
  BM25 does not exist without custom branch-level behaviour — deliberately out of
  POC scope (F004). Title/date are carried on citations when indexed, never inferred.
- **Fail-closed answering/validation.** Missing/invalid citation tags, unknown
  source IDs, malformed validator output, or validator errors yield
  `INSUFFICIENT_EVIDENCE` / **Needs review**, never a guess.
- **No OCR.** Textless/unusable PDFs are skipped and logged (23 at full build).
- **Corpus is not guaranteed NSE-only** (an inspected SEBI order is in the
  collection); provenance is `exchangecirculars.com` listing/detail pages.

---

## Infrastructure

### Runtime & dependencies

- Python **3.14** pinned via `.python-version` (`requires-python = ">=3.14"`);
  managed/locked with `uv` (`uv.lock`, `uv sync --locked`). 3.15 was abandoned —
  see Issues. Package build backend: `uv_build`; `nse-rag = nse_rag:main`.
- Core stack: LlamaIndex 0.14.26, ChromaDB 1.5.9, PyMuPDF 2.2, OpenAI 3.60.0,
  Cohere 6.1.0, ONNX Runtime 1.32.0 (via Chroma), pytest (dev group only).
- `.python-version` is the single source of Python version locally and in CI
  (`uv python install`).

### Local state (gitignored, never committed)

| Path | Contents |
|---|---|
| `.env` | `OPENAI_API_KEY`, `COHERE_API_KEY` (loaded via `uv run --env-file .env`; template `.env.example`, copy with `cp -n`) |
| `data/pdfs/`, `data/metadata/` | Corpus inputs: 7,614 PDFs discovered, 7,612 per-document JSON files on disk (7,611 records loaded at ingest — counts are distinct, see Issues) |
| `data/index/` | Chroma collection + `nodes.jsonl` — 36,853 chunks (~720 MB on the dev host); gitignored |
| `.current` | Active-feature pointer (F006); local-only, gitignored |
| `dist/` | `uv build` outputs (wheel + sdist), gitignored |

Warning: `rg --files` / `git ls-files` return nothing for `data/pdfs` etc. because
they are gitignored — that did **not** mean the corpus was empty (7,614 PDFs were
present when first misread as empty in F001).

### External providers & limits

| Provider | Use | Limits / notes |
|---|---|---|
| OpenAI | `text-embedding-3-small` (index + query embeddings), GPT-4.1-mini (answers + claim checks) | HTTP 429s occurred during full ingestion; retried successfully. Query embeddings are estimated via `cl100k_base` tokenizer, not account usage |
| Cohere | `rerank-v5.0-fast`, only in `hybrid-rerank` | Trial key: 10 calls/min → **all rerank calls must be sequential**, evaluator/benchmark enforce a 6.2s minimum interval. Wrapper exposes no usage data, so Cohere cost is **unavailable**, never estimated as billed |

Costs are estimates, not billing: full-corpus embedding ≈ $0.24 (≈11.80M tokens ×
$0.02/M, Nov 2026 pricing); F003 sampled answers $0.0033/5 answers; per-query
embedding ≈ $0.0000004/call. Re-check provider pricing before quoting.

### CI/CD (GitHub Actions, F006)

- One workflow `.github/workflows/ci.yml` on GitHub-hosted `ubuntu-latest`:
  triggers `push` + `pull_request`; checkout → `astral-sh/setup-uv@v10.4.0` →
  `uv python install` (reads `.python-version`) → `uv sync --locked` →
  `uv run pytest -q` with `IS_TESTING=1` (LlamaIndex `MockLLM` switch — CI needs
  **no credentials, no `.env`, no corpus, no index**).
- Release job: only on `refs/tags/v*`, `needs: test`, `uv build`, then
  `softprops/action-gh-release@v3` attaching `dist/*`.
- Permissions: workflow default `contents: read`; `contents: write` scoped to the
  release job only. No PyPI publishing, no deployment.
- Release procedure (README): merge to `main` → `git tag vX.Y.Z` (new tag every
  time; never move/overwrite) → `git push origin vX.Y.Z` → confirm Release assets.
  **First real tag run is still pending (T005).**

### Testing & evidence discipline

- `uv run pytest -q` — 35 tests (unit/integration with mocks, temp PDFs/indexes).
  `tests/test_compatibility.py` guards the import surface (e.g. `SentenceSplitter`
  lives in `llama_index.core.node_parser`, not top-level re-export).
- Evidence is tracked in three separate tiers and never conflated:
  (1) automated tests, (2) local/deployment smoke, (3) live full-corpus/provider
  verification. Passing mocks never implies a live check passed.
- Repeatable manual failures become regression tests (e.g. rerank pacing test).

### Git workflow

- One feature branch per feature (`feat/nse-rag`, `feat/rag-eval`,
  `feat/perf-cost`, `feat/poc-quality`, `feat/doc-blog`, `feat/github-ci-cd`),
  merged to `main` (PRs #1–#3 so far; perf-cost merged directly). Remote feature
  branches are left in place after merge unless deletion is requested.
- Per `AGENTS.md`: check `git status` before each TODO, stage only task files,
  `git diff --cached --check`, commit only after tests pass, never force-push.

---

## Features delivered

### F001 — NSE corpus ingestion & hybrid RAG (base system)
Page-aware ingestion, local Chroma+BM25 indexes with parity-checked reopen,
three retrieval modes, grounded cited answers, CLI + README/tutorial.
Full build: **7,614 PDFs found → 7,591 indexed, 23 skipped, 36,853 chunks**
(11m46.72s, ≈$0.24 estimated embedding cost). Live spot-checks confirmed exact-ID
and semantic answers citing actual PDF page 1; a bare-ID query correctly returned
insufficient evidence.

### F002 — RAG evaluation & benchmarking
`eval/eval.jsonl`: 24 human-verified labelled queries (6 each exact-ID /
keyword-phrase / semantic / multi-circular), every expected ID checked against
indexed node metadata **and the actual source PDF page**. Sequential evaluator
with inventory guard; metrics collapse duplicate chunks by circular ID.

| Mode | Recall@5 | MRR |
|---|---:|---:|
| Dense | 0.4375 | 0.4063 |
| Hybrid | 0.7083 | 0.5708 |
| Hybrid + Rerank | 0.7292 | 0.7153 |

Answer grounding spot-check: 9/9 sampled answers supported (3/mode) — recorded
separately from retrieval-target hits (see query 14 below). Artifacts:
`eval/results.json`, `eval/report.md`.

### F003 — Performance, cost & failure analysis
10 representative queries × 3 modes (1 warm-up + 3 measured, n=30/mode), serial
rerank pacing. Avg/p50 latency: dense 0.769/0.516s, hybrid 0.698/0.521s,
hybrid-rerank 1.464/1.275s. Five GPT-4.1-mini answers: 1.863s avg, 7,270 in /
228 out tokens ≈ $0.0033. Artifacts: `eval/performance-report.md`,
`eval/performance-results.json`, `eval/failure-analysis.md`.

### F004 — POC quality checks (metadata & citations)
Citations can carry indexed title/date; LLM claim validator labels each claim
**Supported / Unsupported / Needs review** (fail-closed), with passages kept
visible. Manual citation check: 7 citation instances / 5 unique ID+page pairs,
all mapped to the indexed PDF with supporting text on the cited page
(`eval/citation-check.md`). Claim validation: 4 representative claims Supported
and manually confirmed; 1 date-specific claim correctly **Needs review** (June
session passage mapped to a November claim); no obvious false positive/negative
in reviewed examples (`eval/claim-validation.md`). Metadata filters explicitly
omitted (see Architecture).

### F005 — Documentation & engineering blog
README rewritten/verified against CLI+scripts (architecture, provenance,
commands, modes, evidence links, cost boundaries). Nine-part case-study blog
(`docs/005-engineering-blog.md`) distinguishing retrieval scores from grounding,
estimates from billed costs, and quoting only journal-verified figures.

### F006 — GitHub Actions CI/CD
Single workflow (see Infrastructure): credential-free hosted CI on every
push/PR, plus tag-gated package release. Merged PR #3. Hosted CI green on the
feature HEAD and on the PR run; local suite 35 passed with provider keys unset.

---

## Issues encountered & resolutions

| Issue | Where | Resolution / lesson |
|---|---|---|
| CPython 3.15 unusable: Chroma's `onnxruntime` has no 3.15 wheel (max 3.14) | F001 | Pinned Python **3.14** in `.python-version`; `requires-python >=3.14`. Changing Python is an infrastructure decision, not a casual upgrade |
| `SentenceSplitter` not re-exported from `llama_index.core` in resolved LlamaIndex | F001 | Import from `llama_index.core.node_parser`; compatibility test guards the real path |
| Corpus looked empty via `rg --files` because PDFs/metadata are gitignored | F001 | Misread corrected: 7,614 PDFs present. Never infer emptiness from git-aware listings for ignored paths |
| Counts differ by stage: 7,614 PDFs / 7,612 JSON on disk / 7,611 loaded / 7,591 indexed / 23 skipped | F001, F005 | Report each count with its stage; do not collapse into one number |
| Default `uv run pytest -q` failed collecting downloader tests (`scripts/` not on path) | F002 | Fixed properly in T006: `tool.pytest.ini_options.pythonpath = ["scripts"]` in `pyproject.toml` (replaced `PYTHONPATH=scripts` workaround) |
| Cohere trial HTTP 429 (10 calls/min) killed first full evaluation; OpenAI 429s during ingestion | F002, F001, F003 | Serial-only reranking with **6.2s minimum interval** (in evaluator + benchmark, regression-tested); failed run retained as evidence, paced rerun succeeded. Never parallelise rerank |
| Dense mode scored **0.0000** Recall@5/MRR on exact-ID queries | F002 | Hybrid/BM25 recovered them (1.0000). Lesson: dense-only is unsafe for ID-style queries — prefer hybrid, rerank for MRR |
| Rerank **hurt** semantic queries (0.5000 vs hybrid 0.6667 Recall@5; query 14 target dropped from top-5) and query 1 dense miss recovered by hybrid | F002, F003 | Rerank is not universally better; keep per-type/per-query results visible and choose mode by query type, not overall averages alone |
| Grounded ≠ correct target: query 14 reranked answer was Supported by its citations but cited different circulars than the labelled target | F002 | Record retrieval-target hits and answer grounding as separate judgments |
| Claim validator is approximate: can mis-split/map claims; one Nov-2026 claim mapped to a June passage | F004 | Correct outcome was **Needs review**; keep passages visible beside every label; Supported is an aid, not a guarantee |
| `astral-sh/setup-uv@v10` is not a published ref — first hosted CI run failed at action resolution | F006 | Pinned `v10.4.0`. Verify action refs/tags exist before first hosted run |
| LlamaIndex lazily initialises default OpenAI LLM in retrieval tests → credential-free CI failed (3 tests) | F006 | Set `IS_TESTING=1` on the CI test job only → existing `MockLLM` path. Never inject API keys into CI to make tests pass |
| Hosted CI first green only after the two fixes above; cooldowns/duplicated answer generation (18 completions, 9 classified) during F002 | F002, F006 | Record failed/duplicate runs honestly in journals; classify only the designated final runs |
| **OPEN — F006 F001/T005:** no real `v*` tag run or Release-asset inspection yet | F006 | Merge (PR #3) was the prerequisite and is done. Remaining: push a new `v*` tag from `main`, confirm release job runs after CI and assets = wheel + sdist from `uv build`, record run URL/names. Do not move/overwrite an existing tag |

### Known limits (accepted POC scope, not bugs)

- No OCR; 23 textless/unusable PDFs skipped. No exhaustive metadata/identity or
  duplicate/supersession audit — identity checks are spot-checks.
- No incremental/resumable ingestion; no metadata filters; no hosted vector DB.
- Cohere usage/cost unobservable through the LlamaIndex wrapper; all dollar
  figures are dated estimates, not account billing.
- Claim labels and grounding reviews are sampled/manual, not exhaustive
  entailment evaluation.

---

## Important notes

- **Citations:** circular ID + actual PDF page (`page_number`) + passage. The
  metadata `page` field is never a citation. No/insufficient evidence ⇒ explicit
  refusal, no guessing.
- **Mode choice:** hybrid ≫ dense overall; rerank improves MRR (0.5708 → 0.7153)
  but can hurt semantic queries. Default to `hybrid`; use `hybrid-rerank` when
  ranking quality matters and rate limits allow.
- **Rate limits are design constraints:** sequential Cohere (≥6.2s), spaced
  downloads (2s in the downloader). Expect occasional OpenAI 429s on big runs;
  they are retryable, not terminal.
- **Secrets:** keys live only in local `.env` (gitignored); CI must remain
  credential-free (`IS_TESTING=1`, mocks/fixtures only).
- **Releases:** new immutable `v*` tag per release from merged `main`; package
  version in `pyproject.toml` is manually maintained and does **not** auto-follow
  the tag.
- **Evidence hygiene:** keep implementation, automated test, local smoke, and
  live-provider results distinct in journals; never claim unverified success.
  This summary's numbers trace to the per-feature journals and `eval/` artifacts.

## Evidence index

- Journals: `docs/001-nse-rag.md` · `docs/002-rag-evaluation-benchmarking.md` ·
  `docs/003-performance-cost-failure-analysis.md` · `docs/004-poc-quality-checks.md` ·
  `docs/005-documentation-engineering-blog.md` · `docs/006-github-actions-ci-cd.md`
- Eval artifacts: `eval/results.json`, `eval/report.md`, `eval/performance-results.json`,
  `eval/performance-report.md`, `eval/failure-analysis.md`, `eval/citation-check.md`,
  `eval/claim-validation.md`, `eval/eval.jsonl`
- User-facing: `README.md`, `docs/tutorial-001-nse-rag.md`, `docs/005-engineering-blog.md`
- Workflow: `.github/workflows/ci.yml`
