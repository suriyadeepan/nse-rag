"""Qdrant index opening/building. (Chroma backend removed in F10.5 —
the AWS service only reads chunks/vectors; no Chroma, no PDF work.)"""

from __future__ import annotations

import logging
import os as _os
from dataclasses import dataclass
from pathlib import Path

from nse_rag.ingest import extract_pdf_nodes
from nse_rag.manifest import Manifest, file_sha256
from nse_rag.schema import IngestStatus

if False:  # typing only, avoids runtime import cycle cost
    from nse_rag.qdrant_store import QdrantIndexes

LOGGER = logging.getLogger(__name__)
DEFAULT_PDF_DIR = Path("data/pdfs")
DEFAULT_METADATA_DIR = Path("data/metadata")
DEFAULT_INDEX_DIR = Path("data/index")
DEFAULT_COLLECTION_NAME = "nse_circulars_poc"
NODE_CORPUS_FILENAME = "nodes.jsonl"
DEFAULT_BATCH_SIZE = 128


@dataclass(frozen=True)
class IncrementalSummary:
    pending: int
    indexed: int
    failed: int
    nodes_indexed: int


@dataclass(frozen=True)
class IncrementalBuildResult:
    summary: IncrementalSummary
    indexes: "QdrantIndexes"


# --- Qdrant backend (F09.2) -------------------------------------------------

def open_qdrant_indexes(
    index_dir: Path = DEFAULT_INDEX_DIR,
    *,
    url: str | None = None,
    collection_name: str | None = None,
    embedder=None,
    store=None,
) -> "QdrantIndexes":
    """Open the Qdrant backend (the only backend since F10.5)."""
    import os as _os

    from nse_rag.embeddings import EMBEDDING_DIM, RemoteEmbedder
    from nse_rag.qdrant_store import DEFAULT_COLLECTION, QdrantChunkStore, QdrantIndexes

    resolved_embedder = embedder or RemoteEmbedder()
    dim = int(getattr(resolved_embedder, "dim", EMBEDDING_DIM))
    resolved_store = store or QdrantChunkStore.from_url(
        url or _os.environ.get("QDRANT_URL") or "http://127.0.0.1:6333",
        collection=collection_name or _os.environ.get("QDRANT_COLLECTION") or DEFAULT_COLLECTION,
        dim=dim,
        api_key=_os.environ.get("QDRANT_API_KEY") or None,
        int8_quantization=True,
    )
    resolved_store.ensure_collection()
    return QdrantIndexes(store=resolved_store, embedder=resolved_embedder, collection=resolved_store.collection)


def build_qdrant_indexes_incremental(
    pdf_dir: Path = DEFAULT_PDF_DIR,
    metadata_dir: Path = DEFAULT_METADATA_DIR,
    persist_dir: Path = DEFAULT_INDEX_DIR,
    *,
    manifest: Manifest,
    batch_size: int = DEFAULT_BATCH_SIZE,
    embedder=None,
    store=None,
    url: str | None = None,
    collection_name: str | None = None,
    logger: logging.Logger = LOGGER,
    _fail_hook=None,
    limit: int | None = None,
    expected_embedding_model: str | None = None,
) -> "IncrementalBuildResult":
    """Manifest-pending docs -> Qdrant points -> mark indexed (F09.1 contract)."""
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    persist_dir = Path(persist_dir)
    persist_dir.mkdir(parents=True, exist_ok=True)
    indexes = open_qdrant_indexes(
        persist_dir, url=url, collection_name=collection_name, embedder=embedder, store=store
    )
    pending = manifest.pending_for_ingest(limit=limit)
    if pending:
        # A006: never mix vector spaces — fail before writing any point.
        from nse_rag.embeddings import EMBEDDING_DIM, verify_embedder_space
        verify_embedder_space(
            indexes.embedder,
            expected_model=expected_embedding_model or _os.environ.get("EMBEDDING_EXPECTED_MODEL") or None,
            expected_dim=EMBEDDING_DIM,  # permanent 768 since F10.5; probe must match
        )
    indexed = failed = nodes_indexed = 0
    for rec in pending:
        pdf_path = Path(rec.local_path) if rec.local_path else Path(pdf_dir) / f"{rec.legacy_circular_id or rec.doc_id}.pdf"
        try:
            if not pdf_path.exists():
                raise FileNotFoundError(f"pending PDF missing: {pdf_path}")
            nodes = extract_pdf_nodes(pdf_path, {}, doc_metadata=rec)
            if not nodes:
                raise ValueError(f"no usable text extracted from {pdf_path}")
            count = indexes.store.replace_doc(rec.doc_id, nodes, indexes.embedder)
            manifest.mark_status(rec.doc_id, IngestStatus.INDEXED, sha256=file_sha256(pdf_path), chunk_count=count, error=None)
            indexed += 1
            nodes_indexed += count
        except Exception as error:
            logger.warning("Qdrant incremental ingest failed for %s: %s", rec.doc_id, error)
            try:
                manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error=str(error)[:500])
            except KeyError:
                pass
            failed += 1
            continue
        if _fail_hook is not None:
            _fail_hook(rec.doc_id)
    summary = IncrementalSummary(pending=len(pending), indexed=indexed, failed=failed, nodes_indexed=nodes_indexed)
    logger.info("Qdrant incremental ingest: %s", summary)
    return IncrementalBuildResult(summary, indexes)  # type: ignore[arg-type]
