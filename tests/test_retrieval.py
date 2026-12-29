import pytest
from llama_index.core.retrievers.fusion_retriever import FUSION_MODES
from llama_index.core.schema import NodeWithScore, TextNode

import nse_rag.retrieval as retrieval_module
from nse_rag.embeddings import DeterministicEmbedder
from nse_rag.qdrant_store import QdrantChunkStore, QdrantIndexes
from nse_rag.retrieval import COHERE_RERANK_MODEL, RetrievalMode, RetrievalSettings, retrieve


def make_indexes():
    store = QdrantChunkStore.in_memory(dim=768)
    store.ensure_collection()
    idx = QdrantIndexes(store=store, embedder=DeterministicEmbedder(dim=768))
    nodes = []
    for number in range(1, 6):
        nodes.append(TextNode(
            text=f"market circular {number} compliance rules and trading details",
            metadata={"doc_id": f"d{number}", "circular_id": f"c{number}", "page_number": 1},
        ))
    store.upsert_nodes(nodes, idx.embedder)
    return idx


def test_dense_and_hybrid_modes_use_qdrant_and_shared_limits():
    indexes = make_indexes()
    settings = RetrievalSettings(candidate_top_k=4, top_k=2)
    dense = retrieve("market compliance", indexes, mode=RetrievalMode.DENSE, settings=settings)
    hybrid = retrieve("market compliance", indexes, mode=RetrievalMode.HYBRID, settings=settings)
    assert len(dense) == 2 and len(hybrid) == 2


def test_rrf_promotes_a_node_ranked_by_both_retrievers():
    common = TextNode(text="common result")
    dense_only = TextNode(text="dense only")
    bm25_only = TextNode(text="BM25 only")
    fusion = retrieval_module.QueryFusionRetriever(
        retrievers=[None, None], mode=FUSION_MODES.RECIPROCAL_RANK,
        similarity_top_k=3, num_queries=1, use_async=False,
    )
    fused = fusion._reciprocal_rerank_fusion({
        ("query", 0): [NodeWithScore(node=dense_only, score=1.0), NodeWithScore(node=common, score=0.5)],
        ("query", 1): [NodeWithScore(node=bm25_only, score=1.0), NodeWithScore(node=common, score=0.5)],
    })
    assert fused[0].node.node_id == common.node_id
    assert fused[0].score == 2 / 61


def test_reranked_mode_sends_only_hybrid_candidates_to_v5_fast(monkeypatch):
    indexes = make_indexes()
    settings = RetrievalSettings(candidate_top_k=4, top_k=2)
    calls = {}

    class FakeReranker:
        def postprocess_nodes(self, nodes, *, query_bundle):
            calls["candidate_count"] = len(nodes)
            calls["query"] = query_bundle.query_str
            return list(reversed(nodes))

    monkeypatch.setattr(retrieval_module, "CohereRerank",
                        lambda *, model, top_n: (calls.update(model=model, top_n=top_n), FakeReranker())[1])
    results = retrieve("market compliance", indexes, mode=RetrievalMode.HYBRID_RERANK, settings=settings)
    assert calls["model"] == COHERE_RERANK_MODEL == "rerank-v5.0-fast"
    assert calls["top_n"] == 2 and calls["candidate_count"] == 4
    assert calls["query"] == "market compliance"
    assert len(results) == 2


def test_settings_validate_shared_top_k():
    with pytest.raises(ValueError, match="candidate_top_k"):
        RetrievalSettings(candidate_top_k=3, top_k=4)
