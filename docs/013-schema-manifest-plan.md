# F09.1 — Unified Document Schema & SQLite Ingestion Manifest — Plan

- **P001 (R006,T001)** Add `pydantic>=2.12,<3` to dependencies; `uv lock`/`uv sync --locked` check. Verified installed 2.12.5 already.
- **P002 (R001)** `schema.py`: enums, `DocumentMetadata` with field validators (ISIN/symbol normalize+validate, date parse), `dedup_key` property (`{isin}|{filing_date}|{doc_type}|{sha256(norm_title)[:12]}`), `from_legacy_circular_json(raw, pdf_path)`. Node `doc_id` = `exchangecirculars:{circular_id}`.
- **P003 (R002)** `manifest.py`: `Manifest` class (WAL pragmas per spec), `init`/`upsert_discovered -> UpsertStats(inserted,existing,duplicates)`, `mark_status`, `pending_for_ingest` (hashes on-disk file when `indexed`; missing file -> not pending), `stats()`, `backfill_legacy(pdf_dir, metadata_dir, corpus_path)`.
- **P004 (R005)** `ingest.py`: `extract_pdf_nodes(..., doc_metadata: DocumentMetadata|None)` — when given, node metadata gains canonical fields (`doc_id,doc_type,source_system,legacy_circular_id,isin,symbol,filing_date`) while keeping existing F001 fields; dict path unchanged.
- **P005 (R003)** `index_store.py`: `build_local_indexes_incremental(...)` — opens/creates collection; loads `nodes.jsonl` corpus (missing corpus + existing collection -> fail closed error); per pending doc: extract nodes with deterministic node ids (`sha256(doc_id|page|ordinal)[:32]`), delete prior nodes for that `doc_id` from Chroma+corpus, insert, flush corpus, then `mark_status(indexed, sha256, chunk_count)`; failures -> `mark_status(failed,error)`, run continues/reports. Crash before mark -> resume reprocesses idempotently.
- **P006 (R004)** `cli.py`: `manifest init|backfill-legacy|stats` subcommands; `ingest --incremental --manifest`.
- **P007 (acceptance)** Tests `test_schema.py`/`test_manifest.py`/`test_ingest_inc.py` (MockEmbedding, temp dirs, crash simulated by raising mid-batch via injected failure then rerun); full suite; local backfill smoke (detached, polled) with stage-count reconciliation vs F001 baseline recorded in journal.

## Decisions ($decide)
- A001 DECIDED: branch/docs deviations above (AGENTS.md over spec literals).
- A002 DECIDED: backfill status mapping — PDF+metadata+present-in-corpus -> `indexed` (sha+chunk_count from corpus); PDF present, not in corpus -> `downloaded` (pending for incremental); metadata without PDF -> `discovered`; PDF without metadata -> `discovered`, title=stem, doc_id=`exchangecirculars:{stem}`. Stage differences vs 7,591 explained in journal, never faked.
- A003 REV1SED (evidence, see journal 2026-12-24): duplicate only on shared-ISIN dedup_key or byte-identical SHA-256. Title+date alone falsely dup'd 302 distinct circulars.
- A004 DECIDED: deterministic node ids in incremental path only; full-rebuild path byte-unchanged.
- A005 DECIDED: no `IS_TESTING` env dependence needed — tests use MockEmbedding + tmp_path as existing suites do.

## Risks
- Incremental delete-by-metadata on Chroma: use collection.delete(where={doc_id}) guarded fallback to id-based delete from loaded corpus ids.
- Corpus rewrite per doc on 66MB nodes.jsonl is O(n) per doc — acceptable for pending-sized batches; batch corpus rewrite once per run but mark indexed per doc after Chroma insert+corpus flush at run end would break crash parity. Mitigation: rewrite corpus after each doc (rewrite is local file copy of in-memory node list; for full-corpus backfill-sized runs this is slow but backfill does not use incremental path).
