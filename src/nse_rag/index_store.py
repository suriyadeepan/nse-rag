"""Local Chroma persistence and same-run BM25 query state."""

from __future__ import annotations

import hashlib
import logging
import os as _os
from dataclasses import dataclass
from pathlib import Path

import chromadb
from llama_index.core import StorageContext, VectorStoreIndex
from llama_index.core.base.embeddings.base import BaseEmbedding
from llama_index.core.schema import TextNode
from llama_index.embeddings.openai import OpenAIEmbedding
from llama_index.retrievers.bm25 import BM25Retriever
from llama_index.vector_stores.chroma import ChromaVectorStore

from nse_rag.ingest import discover_pdfs, extract_pdf_nodes, iter_pdf_nodes, load_metadata_for_pdfs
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
EMBEDDING_MODEL = "text-embedding-3-small"
ID_READ_BATCH_SIZE = 1000


@dataclass(frozen=True)
class IngestionSummary:
    pdfs_found: int
    metadata_records_loaded: int
    documents_indexed: int
    documents_skipped: int
    nodes_indexed: int


@dataclass(frozen=True)
class LocalIndexes:
    dense_index: VectorStoreIndex
    bm25_retriever: BM25Retriever | None
    node_count: int


@dataclass(frozen=True)
class IndexBuildResult:
    summary: IngestionSummary
    indexes: LocalIndexes


def _read_node_corpus(path: Path) -> list[TextNode]:
    if not path.exists():
        raise FileNotFoundError(f"Local BM25 node corpus is missing: {path}")
    with path.open(encoding="utf-8") as node_file:
        return [TextNode.model_validate_json(line) for line in node_file if line.strip()]


def _write_node_batch(node_file, nodes: list[TextNode]) -> None:
    for node in nodes:
        node_file.write(node.model_dump_json() + "\n")


def _embedding_model(model: BaseEmbedding | None) -> BaseEmbedding:
    return model or OpenAIEmbedding(model=EMBEDDING_MODEL)


def open_local_indexes(
    persist_dir: Path = DEFAULT_INDEX_DIR,
    *,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    embedding_model: BaseEmbedding | None = None,
) -> LocalIndexes:
    """Reopen Chroma and reconstruct BM25 from the exact persisted node corpus."""
    persist_dir = Path(persist_dir)
    client = chromadb.PersistentClient(path=str(persist_dir))
    try:
        collection = client.get_collection(collection_name)
    except chromadb.errors.NotFoundError as error:
        raise FileNotFoundError(
            f"Chroma collection {collection_name!r} is missing in {persist_dir}"
        ) from error

    vector_store = ChromaVectorStore(chroma_collection=collection)
    nodes = _read_node_corpus(persist_dir / NODE_CORPUS_FILENAME)
    chroma_ids: set[str] = set()
    collection_count = collection.count()
    for offset in range(0, collection_count, ID_READ_BATCH_SIZE):
        ids_page = collection.get(
            limit=ID_READ_BATCH_SIZE,
            offset=offset,
            include=[],
        )["ids"]
        chroma_ids.update(ids_page)
    node_ids = {node.node_id for node in nodes}
    if len(nodes) != collection_count or node_ids != chroma_ids:
        raise ValueError(
            "Local BM25 node corpus and Chroma collection do not contain the same nodes "
            f"(nodes={len(nodes)}, Chroma={collection_count})"
        )

    dense_index = VectorStoreIndex.from_vector_store(
        vector_store,
        embed_model=_embedding_model(embedding_model),
    )
    bm25_retriever = BM25Retriever.from_defaults(nodes=nodes) if nodes else None
    return LocalIndexes(dense_index, bm25_retriever, len(nodes))


def build_local_indexes(
    pdf_dir: Path = DEFAULT_PDF_DIR,
    metadata_dir: Path = DEFAULT_METADATA_DIR,
    persist_dir: Path = DEFAULT_INDEX_DIR,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    embedding_model: BaseEmbedding | None = None,
    logger: logging.Logger = LOGGER,
) -> IndexBuildResult:
    """Build a clean local Chroma collection and matching BM25 query state.

    PDF extraction is streamed one document at a time and dense writes are
    bounded to ``batch_size`` nodes. The node corpus persisted alongside Chroma
    is the source used to reconstruct BM25 when the index is reopened.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")

    pdf_paths = discover_pdfs(Path(pdf_dir))
    metadata_result = load_metadata_for_pdfs(pdf_paths, Path(metadata_dir), logger=logger)
    persist_dir = Path(persist_dir)
    persist_dir.mkdir(parents=True, exist_ok=True)

    client = chromadb.PersistentClient(path=str(persist_dir))
    if collection_name in {collection.name for collection in client.list_collections()}:
        client.delete_collection(collection_name)
    collection = client.create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},
    )
    vector_store = ChromaVectorStore(chroma_collection=collection)
    storage_context = StorageContext.from_defaults(vector_store=vector_store)
    model = _embedding_model(embedding_model)
    dense_index = VectorStoreIndex(
        [],
        storage_context=storage_context,
        embed_model=model,
    )

    pending_nodes: list[TextNode] = []
    documents_indexed = 0
    documents_skipped = 0
    nodes_indexed = 0
    corpus_path = persist_dir / NODE_CORPUS_FILENAME

    def flush(node_file) -> None:
        nonlocal nodes_indexed
        if not pending_nodes:
            return
        dense_index.insert_nodes(pending_nodes)
        _write_node_batch(node_file, pending_nodes)
        nodes_indexed += len(pending_nodes)
        pending_nodes.clear()

    with corpus_path.open("w", encoding="utf-8") as node_file:
        for pdf_path, nodes in iter_pdf_nodes(
            pdf_paths,
            metadata_result.by_pdf,
            logger=logger,
        ):
            if not nodes:
                documents_skipped += 1
                continue
            documents_indexed += 1
            for node in nodes:
                pending_nodes.append(node)
                if len(pending_nodes) == batch_size:
                    flush(node_file)
        flush(node_file)

    summary = IngestionSummary(
        pdfs_found=len(pdf_paths),
        metadata_records_loaded=metadata_result.records_loaded,
        documents_indexed=documents_indexed,
        documents_skipped=documents_skipped,
        nodes_indexed=nodes_indexed,
    )
    logger.info(
        "Ingestion summary: PDFs found=%d metadata records loaded=%d documents indexed=%d "
        "documents skipped=%d nodes indexed=%d",
        summary.pdfs_found,
        summary.metadata_records_loaded,
        summary.documents_indexed,
        summary.documents_skipped,
        summary.nodes_indexed,
    )

    indexes = open_local_indexes(
        persist_dir,
        collection_name=collection_name,
        embedding_model=model,
    )
    return IndexBuildResult(summary, indexes)


@dataclass(frozen=True)
class IncrementalSummary:
    pending: int
    indexed: int
    failed: int
    nodes_indexed: int


@dataclass(frozen=True)
class IncrementalBuildResult:
    summary: IncrementalSummary
    indexes: LocalIndexes


def _deterministic_node_id(doc_id: str, page_number: object, ordinal: int) -> str:
    return hashlib.sha256(f"{doc_id}|{page_number}|{ordinal}".encode()).hexdigest()[:32]


def _belongs_to(node: TextNode, doc_ids: set[str], legacy_ids: set[str]) -> bool:
    meta = node.metadata or {}
    if meta.get("doc_id") in doc_ids:
        return True
    return bool(legacy_ids) and meta.get("circular_id") in legacy_ids


def _rewrite_corpus(corpus_path: Path, nodes: list[TextNode]) -> None:
    tmp_path = corpus_path.with_suffix(".jsonl.tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        for node in nodes:
            fh.write(node.model_dump_json() + "\n")
    tmp_path.replace(corpus_path)


def build_local_indexes_incremental(
    pdf_dir: Path = DEFAULT_PDF_DIR,
    metadata_dir: Path = DEFAULT_METADATA_DIR,
    persist_dir: Path = DEFAULT_INDEX_DIR,
    *,
    manifest: Manifest,
    batch_size: int = DEFAULT_BATCH_SIZE,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    embedding_model: BaseEmbedding | None = None,
    logger: logging.Logger = LOGGER,
    _fail_hook=None,
    limit: int | None = None,
) -> IncrementalBuildResult:
    """Embed only manifest-pending docs into the existing collection.

    Per document, in order: extract -> delete prior nodes for the doc ->
    insert new nodes -> rewrite corpus -> mark ``indexed``. A crash before
    the mark leaves the doc pending and the rerun reprocesses it idempotently
    (deterministic node ids). Startup reconciles corpus/Chroma drift only
    for pending docs; drift elsewhere fails closed.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    persist_dir = Path(persist_dir)
    persist_dir.mkdir(parents=True, exist_ok=True)
    pending = manifest.pending_for_ingest(limit=limit)
    pending_ids = {rec.doc_id for rec in pending}
    pending_legacy = {rec.legacy_circular_id for rec in pending if rec.legacy_circular_id}

    client = chromadb.PersistentClient(path=str(persist_dir))
    names = {c.name for c in client.list_collections()}
    if collection_name in names:
        collection = client.get_collection(collection_name)
    else:
        collection = client.create_collection(name=collection_name, metadata={"hnsw:space": "cosine"})
    vector_store = ChromaVectorStore(chroma_collection=collection)
    storage_context = StorageContext.from_defaults(vector_store=vector_store)
    model = _embedding_model(embedding_model)
    dense_index = VectorStoreIndex([], storage_context=storage_context, embed_model=model)

    corpus_path = persist_dir / NODE_CORPUS_FILENAME
    corpus: dict[str, TextNode] = {}
    if corpus_path.exists():
        for node in _read_node_corpus(corpus_path):
            corpus[node.node_id] = node
    chroma_ids: set[str] = set()
    for offset in range(0, collection.count(), ID_READ_BATCH_SIZE):
        chroma_ids.update(collection.get(limit=ID_READ_BATCH_SIZE, offset=offset, include=[])["ids"])

    # Reconcile drift restricted to pending docs; anything else fails closed.
    orphan_corpus = [nid for nid in corpus if nid not in chroma_ids]
    for nid in orphan_corpus:
        if _belongs_to(corpus[nid], pending_ids, pending_legacy):
            del corpus[nid]
        else:
            raise ValueError(f"node corpus/Chroma drift outside pending docs: {nid}")
    orphan_chroma = [nid for nid in chroma_ids if nid not in corpus]
    if orphan_chroma:
        keep_pending = {nid for nid, n in corpus.items() if _belongs_to(n, pending_ids, pending_legacy)}
        # ids only in Chroma cannot be attributed; only tolerate when corpus was rebuilt
        if not corpus:
            collection.delete(ids=orphan_chroma)
        else:
            raise ValueError(f"Chroma nodes missing from corpus: {orphan_chroma[:3]}")

    indexed = failed = nodes_indexed = 0
    for rec in pending:
        pdf_path = Path(rec.local_path) if rec.local_path else Path(pdf_dir) / f"{rec.legacy_circular_id or rec.doc_id}.pdf"
        try:
            if not pdf_path.exists():
                raise FileNotFoundError(f"pending PDF missing: {pdf_path}")
            nodes = extract_pdf_nodes(pdf_path, {}, doc_metadata=rec)
            if not nodes:
                raise ValueError(f"no usable text extracted from {pdf_path}")
            for ordinal, node in enumerate(nodes):
                node.id_ = _deterministic_node_id(rec.doc_id, node.metadata.get("page_number"), ordinal)
            old_ids = [nid for nid, n in corpus.items() if _belongs_to(n, {rec.doc_id}, {rec.legacy_circular_id} if rec.legacy_circular_id else set())]
            if old_ids:
                collection.delete(ids=old_ids)
                for nid in old_ids:
                    corpus.pop(nid, None)
            for start in range(0, len(nodes), batch_size):
                dense_index.insert_nodes(nodes[start:start + batch_size])
            for node in nodes:
                corpus[node.node_id] = node
            _rewrite_corpus(corpus_path, list(corpus.values()))
            manifest.mark_status(rec.doc_id, IngestStatus.INDEXED, sha256=file_sha256(pdf_path), chunk_count=len(nodes), error=None)
            indexed += 1
            nodes_indexed += len(nodes)
        except Exception as error:  # per-doc isolation; rerun resumes via manifest
            logger.warning("Incremental ingest failed for %s: %s", rec.doc_id, error)
            try:
                manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error=str(error)[:500])
            except KeyError:
                pass
            failed += 1
            continue
        if _fail_hook is not None:
            _fail_hook(rec.doc_id)

    if not corpus_path.exists():
        _rewrite_corpus(corpus_path, list(corpus.values()))
    summary = IncrementalSummary(pending=len(pending), indexed=indexed, failed=failed, nodes_indexed=nodes_indexed)
    logger.info("Incremental ingest: %s", summary)
    indexes = open_local_indexes(persist_dir, collection_name=collection_name, embedding_model=model)
    return IncrementalBuildResult(summary, indexes)


# --- Qdrant backend (F09.2) -------------------------------------------------

def open_qdrant_indexes(
    index_dir: Path = DEFAULT_INDEX_DIR,
    *,
    url: str | None = None,
    collection_name: str | None = None,
    embedder=None,
    store=None,
) -> "QdrantIndexes":
    """Open the Qdrant backend; chroma remains the default until parity."""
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
        from nse_rag.embeddings import verify_embedder_space
        verify_embedder_space(
            indexes.embedder,
            expected_model=expected_embedding_model or _os.environ.get("EMBEDDING_EXPECTED_MODEL") or None,
            expected_dim=1536,  # collection dimension (F09.2); probe must match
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
