"""Resumable migration: nodes.jsonl (+ manifest) -> Qdrant (F09.2 R007).

Reads chunk text/metadata from the legacy corpus, reconciles identity
against the F09.1 manifest (falling back to exchangecirculars:{circular_id}),
regenerates dense vectors via the A001 embedding endpoint, and upserts
deterministic points in batches. Re-running resumes safely: points are
idempotent by UUIDv5(doc_id, page, ordinal). The 23 manifest `downloaded`
records are NOT ingested here; they stay pending for incremental ingest.
Inventory is reported by identity and never forced to match.
"""

from __future__ import annotations

import argparse
import json
import logging
from collections import Counter, defaultdict
from pathlib import Path

from nse_rag.embeddings import RemoteEmbedder
from nse_rag.index_store import DEFAULT_INDEX_DIR, NODE_CORPUS_FILENAME
from nse_rag.manifest import Manifest
from nse_rag.qdrant_store import QdrantChunkStore
from llama_index.core.schema import TextNode

LOGGER = logging.getLogger("migrate_to_qdrant")


def _load_legacy_map(manifest: Manifest) -> dict[str, object]:
    cache: dict[str, object] = {}
    return cache  # populated lazily via get_by_legacy_circular_id in loop


def migrate(
    index_dir: Path = DEFAULT_INDEX_DIR,
    *,
    manifest_path: Path | None = None,
    batch_size: int = 256,
    limit: int | None = None,
    store: QdrantChunkStore | None = None,
    embedder=None,
    logger: logging.Logger = LOGGER,
) -> dict:
    index_dir = Path(index_dir)
    corpus_path = index_dir / NODE_CORPUS_FILENAME
    if not corpus_path.exists():
        raise FileNotFoundError(f"legacy node corpus missing: {corpus_path}")
    manifest = Manifest(manifest_path or (index_dir / "manifest.sqlite3"))
    embedder = embedder or RemoteEmbedder()
    store = store or QdrantChunkStore.from_url(
        __import__("os").environ.get("QDRANT_URL") or "http://127.0.0.1:6333",
        collection=__import__("os").environ.get("QDRANT_COLLECTION") or "nse_equity_chunks",
        dim=int(getattr(embedder, "dim", 1536)),
    )
    store.ensure_collection()

    per_doc_page: dict[tuple[str, int], int] = defaultdict(int)
    seen_docs: set[str] = set()
    chunks = 0
    pending: list[TextNode] = []
    ordinals: dict[tuple[str, int], int] = {}
    mismatches: Counter[str] = Counter()

    def flush() -> int:
        nonlocal pending, ordinals
        if not pending:
            return 0
        n = store.upsert_nodes(pending, embedder, ordinals=ordinals)
        pending = []
        ordinals = {}
        logger.info("progress: chunks=%d points_flushed=%d", chunks, n)
        return n

    try:
        with corpus_path.open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                raw = json.loads(line)
                meta = dict(raw.get("metadata") or {})
                circular_id = str(meta.get("circular_id") or "")
                rec = manifest.get_by_legacy_circular_id(circular_id) if circular_id else None
                doc_id = rec.doc_id if rec else f"exchangecirculars:{circular_id}"
                if rec is None and circular_id:
                    mismatches["no_manifest_record"] += 1
                page = int(meta.get("page_number") or 1)
                ordinal = per_doc_page[(doc_id, page)]
                per_doc_page[(doc_id, page)] += 1
                payload_meta = dict(meta)
                payload_meta["doc_id"] = doc_id
                payload_meta.setdefault("legacy_circular_id", circular_id or None)
                if rec is not None:
                    payload_meta.update(
                        doc_type=rec.doc_type.value, source_system=rec.source_system.value,
                        symbol=rec.symbol, isin=rec.isin, company_name=rec.company_name,
                        fiscal_period=rec.fiscal_period, category=rec.category,
                        source_url=rec.source_url, local_path=rec.local_path,
                        sha256=rec.sha256, file_size_bytes=rec.file_size_bytes,
                        supersedes_doc_id=rec.supersedes_doc_id,
                        filing_date=rec.filing_date.isoformat() if rec.filing_date else None,
                        title=rec.title,
                    )
                else:
                    payload_meta.setdefault("doc_type", "exchange_circular")
                node = TextNode(text=raw.get("text") or "", metadata=payload_meta)
                if (doc_id, page) not in ordinals:
                    ordinals[(doc_id, page)] = ordinal
                pending.append(node)
                seen_docs.add(doc_id)
                chunks += 1
                if len(pending) >= batch_size:
                    flush()
                if limit and chunks >= limit:
                    break
        flushed = flush()
        _ = flushed
        manifest_stats = {
            f"{dt}/{st}": n for (dt, st), n in manifest.stats().items()
        }
        report = {
            "chunks_read": chunks,
            "documents_seen": len(seen_docs),
            "points_in_qdrant": store.count(),
            "manifest_stats": manifest_stats,
            "mismatches": dict(mismatches),
            "expected_f001": {"pdfs": 7591, "chunks": 36853},
        }
        logger.info("migration report: %s", report)
        return report
    finally:
        manifest.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate legacy nodes.jsonl corpus to Qdrant")
    parser.add_argument("--index-dir", type=Path, default=DEFAULT_INDEX_DIR)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--limit", type=int, default=None, help="only migrate first N chunks (smoke)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    report = migrate(args.index_dir, manifest_path=args.manifest, batch_size=args.batch_size, limit=args.limit)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
