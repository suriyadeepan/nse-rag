import hashlib
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from llama_index.core.schema import TextNode

from nse_rag.api import create_app
from nse_rag.embeddings import DeterministicEmbedder
from nse_rag.filters import QueryFilter
from nse_rag.qdrant_store import DENSE_VECTOR, QdrantChunkStore, deterministic_point_id
from nse_rag.qdrant_store import QdrantIndexes
from nse_rag.retrieval import RetrievalMode, retrieve

DIM = 64


def _node(doc_id, text, *, symbol=None, isin=None, doc_type="exchange_circular", filing_date="2024-06-01", page=1, circular_id="C1"):
    meta = {
        "doc_id": doc_id, "circular_id": circular_id, "page_number": page,
        "doc_type": doc_type, "title": "T", "date": filing_date,
    }
    if symbol:
        meta["symbol"] = symbol
    if isin:
        meta["isin"] = isin
    if filing_date:
        meta["filing_date"] = filing_date
    return TextNode(text=text, metadata=meta)


def _indexes():
    store = QdrantChunkStore.in_memory(dim=DIM)
    store.ensure_collection()
    return QdrantIndexes(store=store, embedder=DeterministicEmbedder(dim=DIM))


def test_upsert_search_dense_and_deterministic_ids():
    idx = _indexes()
    idx.store.upsert_nodes([_node("d1", "trading hours circular")], idx.embedder)
    assert idx.store.count() == 1
    assert deterministic_point_id("d1", 1, 0) == deterministic_point_id("d1", 1, 0)
    assert deterministic_point_id("d1", 1, 0) != deterministic_point_id("d2", 1, 0)
    hits = retrieve("trading hours", idx, mode=RetrievalMode.DENSE, settings=_settings())
    assert hits and hits[0].node.metadata["doc_id"] == "d1"


def _settings():
    from nse_rag.retrieval import RetrievalSettings
    return RetrievalSettings(candidate_top_k=10, top_k=5)


def test_default_collection_uses_uint8_storage():
    from qdrant_client import models

    store = QdrantChunkStore.in_memory(collection="uint8default", dim=DIM)
    store.ensure_collection()
    dense = store.client.get_collection("uint8default").config.params.vectors["dense"]
    assert dense.datatype == models.Datatype.UINT8
    assert dense.quantization_config is None
    assert dense.on_disk is True


def test_ensure_collection_rejects_fp32_collection():
    from qdrant_client import models

    store = QdrantChunkStore.in_memory(collection="fp32legacy", dim=DIM)
    store.client.create_collection(
        "fp32legacy",
        vectors_config={DENSE_VECTOR: models.VectorParams(size=DIM, distance=models.Distance.COSINE)},
    )
    with pytest.raises(ValueError, match="not uint8"):
        store.ensure_collection()


def test_byte_identical_docs_keep_distinct_points():
    idx = _indexes()
    idx.store.upsert_nodes([
        _node("dupA", "same text", circular_id="A"),
        _node("dupB", "same text", circular_id="B"),
    ], idx.embedder)
    assert idx.store.count() == 2


def test_filters_apply_pre_fusion_in_all_modes():
    idx = _indexes()
    idx.store.upsert_nodes([
        _node("infy1", "trading requirements changed completely", symbol="INFY", filing_date="2024-06-01"),
        _node("tcs1", "trading requirements changed completely", symbol="TCS", filing_date="2024-06-01"),
    ], idx.embedder)
    qf = QueryFilter(symbol="INFY")
    for mode in (RetrievalMode.DENSE, RetrievalMode.HYBRID):
        hits = retrieve("trading requirements", idx, mode=mode, settings=_settings(), filters=qf)
        assert hits, mode
        assert all(h.node.metadata.get("symbol") == "INFY" for h in hits), mode


def test_date_and_doc_type_filters():
    idx = _indexes()
    idx.store.upsert_nodes([
        _node("old", "trading alpha", filing_date="2020-01-01", doc_type="exchange_circular"),
        _node("new", "trading alpha", filing_date="2024-01-01", doc_type="financial_result"),
    ], idx.embedder)
    hits = retrieve("trading", idx, mode=RetrievalMode.HYBRID, settings=_settings(),
                     filters=QueryFilter(from_date="2023-01-01", to_date="2024-12-31"))
    assert [h.node.metadata["doc_id"] for h in hits] == ["new"]
    hits = retrieve("trading", idx, mode=RetrievalMode.HYBRID, settings=_settings(),
                     filters=QueryFilter(doc_type="exchange_circular"))
    assert [h.node.metadata["doc_id"] for h in hits] == ["old"]


def test_replace_doc_removes_stale_points():
    idx = _indexes()
    idx.store.upsert_nodes([_node("d1", "old wording alpha"), _node("d1", "old wording beta", page=2)], idx.embedder)
    assert idx.store.count() == 2
    idx.store.replace_doc("d1", [_node("d1", "new wording gamma")], idx.embedder)
    assert idx.store.count() == 1
    hits = retrieve("new wording gamma", idx, mode=RetrievalMode.DENSE, settings=_settings())
    assert hits[0].node.metadata["doc_id"] == "d1"


def test_migration_small_corpus(tmp_path):
    import sys
    sys.path.insert(0, "scripts")
    from migrate_to_qdrant import migrate

    index_dir = tmp_path / "index"
    index_dir.mkdir()
    lines = []
    for i, (cid, page, text) in enumerate([("C100", 1, "alpha trading"), ("C100", 1, "beta trading"), ("C200", 1, "gamma circular")]):
        lines.append(json.dumps({"text": text, "metadata": {"circular_id": cid, "page_number": page, "title": "T"}}))
    (index_dir / "nodes.jsonl").write_text("\n".join(lines) + "\n")
    store = QdrantChunkStore.in_memory(dim=DIM)
    report = migrate(index_dir, batch_size=2, store=store, embedder=DeterministicEmbedder(dim=DIM))
    assert report["chunks_read"] == 3
    assert report["documents_seen"] == 2
    assert report["points_in_qdrant"] == 3


def test_api_rejects_invalid_filter_isin():
    digest = hashlib.sha256(b"k").hexdigest()
    captured = {}

    def fake_retrieve(q, indexes, *, mode, settings, filters=None):
        captured["filters"] = filters
        return []

    def fake_answer(q, passages):
        return SimpleNamespace(answer="x", insufficient_evidence=True, references=[], claims=[], validation_note="")

    app = create_app(indexes=SimpleNamespace(node_count=1), retrieve_fn=fake_retrieve,
                     answer_fn=fake_answer, api_key_sha256=digest)
    with TestClient(app, headers={"Authorization": "Bearer k"}) as client:
        bad = client.post("/api/query", json={"question": "q?", "filters": {"isin": "BAD"}})
        assert bad.status_code == 400
        good = client.post("/api/query", json={"question": "q?", "filters": {"symbol": "infy"}})
        assert good.status_code == 200
        assert captured["filters"].symbol == "INFY"


def test_query_stopwords_removed_but_id_kept():
    import zlib
    from nse_rag.qdrant_store import QUERY_STOPWORDS, sparse_vector
    sv = sparse_vector("What is the subject of NSE circular ABC999?", drop_stopwords=True)
    def idx(tok):
        return zlib.crc32(tok.encode()) & 0x7FFFFFFF
    assert idx("abc999") in sv.indices
    assert idx("the") not in sv.indices
    assert idx("circular") not in sv.indices
    assert "circular" in QUERY_STOPWORDS


def test_hybrid_id_query_not_drowned_by_stopwords():
    idx = _indexes()
    filler = " ".join(["what is the subject of nse circular trading notice"] * 20)
    docs = [_node(f"filler{i}", filler, circular_id=f"F{i}") for i in range(6)]
    docs.append(_node("target", "Circular ID: abc999zz Title Herbicide approval provisional empanelled algorithmic trading firm", circular_id="abc999zz"))

    idx.store.upsert_nodes(docs, idx.embedder)
    hits = retrieve("What is the subject of NSE circular abc999zz?", idx, mode=RetrievalMode.HYBRID, settings=_settings())
    assert hits and hits[0].node.metadata["doc_id"] == "target"
