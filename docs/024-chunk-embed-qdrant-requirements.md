# F10.4 Requirements — Chunking, Embedding & Local Qdrant (proof week)

Source spec: `docs/feat/F10.4-chunk-embed-qdrant.md` (local). Decisions A001–A007 resolved 2026-12-29.

- Input: F10.3 FINAL keep set only — 518 docs (2026-12-21..29), ~4,040 est. chunks.
  F10.1 REVIEW (293) untouched. Original circular docs (F001, 7,548) fully separate:
  not read, not re-embedded, not copied into the new collection.
- Chunking: reuse F001 recipe — `SentenceSplitter` 500/50, PyMuPDF per-page for PDF
  (real 1-based page), F10.3 tag-strip for HTML (page_number=1 per A002).
- Embedding: OpenCode Go Qwen3-Embedding-8B, dim=768 via the route's dimension
  parameter (A001/A006). Preflight must assert route serves embeddings and every
  vector is exactly 768. No silent fallback to another model/dim.
- Cost: ledger for every paid call (probe/bulk/retries). Report avg cost/chunk,
  per-call, per-1k-tokens (as priced) + cumulative total. A007 gate: probe
  projection reported before bulk; hard stop past 125% of projection.
- Storage: new dedicated local Qdrant collection, INT8 scalar quantization from
  day 1 (A003), deterministic UUIDv5 point IDs, payload indexes (symbol/ISIN/tier/
  doc_type/date). `indexed` set only after vectors persist (fail-closed).
- Reuse-first: existing manifest/`append_raw_meta`, extractors, embedder interface,
  `qdrant_store.py`, `filters.py`, `migrate_to_qdrant.py` run shape,
  `evaluate_qdrant.py` harness, local docker-compose Qdrant. New code = glue only.
- Discipline: copy-proof probe → backup `bak-f104-pre-chunkembed` → caffeinated
  bulk (>20 min) → audit `eval/f10.4-chunkembed-audit.md/.json`. F001 stays 7,548.
- Snapshot + restore test locally. No AWS, no EC2/Terraform, no Gemma, no downloads.
- Tests offline (DeterministicEmbedder stub for the paid route).
  Full suite `IS_TESTING=1 uv run pytest -q` (baseline 231 on main).
