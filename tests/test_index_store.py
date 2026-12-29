"""Qdrant index_store smoke tests (Chroma backend removed in F10.5)."""

import json

import pymupdf

from nse_rag.embeddings import DeterministicEmbedder
from nse_rag.index_store import build_qdrant_indexes_incremental
from nse_rag.manifest import Manifest
from nse_rag.qdrant_store import QdrantChunkStore


def test_qdrant_incremental_build_indexes_pdf(tmp_path):
    pdf_dir = tmp_path / "pdfs"; meta_dir = tmp_path / "meta"; pdf_dir.mkdir(); meta_dir.mkdir()
    doc = pymupdf.open(); page = doc.new_page()
    page.insert_text((72, 72), "alpha market rule passage")
    pdf_path = pdf_dir / "circular-123.pdf"; doc.save(pdf_path); doc.close()
    (meta_dir / "circular-123.json").write_text(json.dumps(
        {"circular_id": "C-123", "title": "Rules", "pdf_local_path": str(pdf_path)}))
    index_dir = tmp_path / "index"
    store = QdrantChunkStore.in_memory(dim=768); store.ensure_collection()
    with Manifest(index_dir / "manifest.sqlite3") as m:
        m.backfill_legacy(pdf_dir, meta_dir)
        result = build_qdrant_indexes_incremental(
            pdf_dir, meta_dir, index_dir, manifest=m,
            embedder=DeterministicEmbedder(dim=768), store=store)
    assert result.summary.indexed == 1
    assert result.summary.nodes_indexed >= 1
    assert result.indexes.node_count == result.summary.nodes_indexed
