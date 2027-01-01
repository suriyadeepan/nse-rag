"""Qdrant-backed chunk store (F09.2): dense + client-side sparse BM25-IDF.

Deterministic UUIDv5 point IDs from (doc_id, page_number, ordinal) keep
retried migration/ingestion idempotent and preserve distinct identities
for byte-identical duplicate PDFs. Sparse vectors are raw token counts
with Qdrant's IDF modifier applying corpus weighting server-side (local
mode included), so the app needs no persisted IDF table.
"""

from __future__ import annotations

import hashlib
import re
import uuid
import zlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llama_index.core.schema import NodeWithScore, TextNode
from qdrant_client import QdrantClient, models

from nse_rag.embeddings import EMBEDDING_DIM, Embedder
from nse_rag.filters import QueryFilter

DEFAULT_COLLECTION = "nse_equity_chunks"
DENSE_VECTOR = "dense"
SPARSE_VECTOR = "bm25"
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)
_POINT_NAMESPACE = uuid.UUID("6f1f2a3c-9f09-4a2d-8b7e-0135c0ffee00")

PAYLOAD_INDEXES: dict[str, models.PayloadSchemaType] = {
    "doc_id": models.PayloadSchemaType.KEYWORD,
    "doc_type": models.PayloadSchemaType.KEYWORD,
    "symbol": models.PayloadSchemaType.KEYWORD,
    "isin": models.PayloadSchemaType.KEYWORD,
    "filing_date": models.PayloadSchemaType.KEYWORD,
    "legacy_circular_id": models.PayloadSchemaType.KEYWORD,
    "tier": models.PayloadSchemaType.KEYWORD,
    "source_system": models.PayloadSchemaType.KEYWORD,
}


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


# Query-side stopwords: grammatical words plus corpus boilerplate tokens
# ("circular/subject/nse" appear in nearly every chunk header). Qdrant's IDF
# modifier keeps all weights positive, so very common tokens drown rare
# discriminative tokens (e.g. circular IDs) in full-sentence queries —
# unlike rank_bm25, whose IDF goes <=0 for such terms. Index-time encoding
# is unchanged; only queries drop these tokens.
QUERY_STOPWORDS = frozenset({
    "what", "is", "the", "of", "a", "an", "in", "on", "for", "to", "by",
    "are", "was", "were", "be", "been", "does", "do", "did", "which", "who",
    "when", "where", "why", "how", "and", "or", "as", "at", "from", "with",
    "into", "about", "subject", "nse", "circular", "circulars",
})


def sparse_vector(text: str, *, drop_stopwords: bool = False) -> models.SparseVector:
    tokens = tokenize(text)
    if drop_stopwords:
        filtered = [tok for tok in tokens if tok not in QUERY_STOPWORDS]
        tokens = filtered or tokens
    counts = Counter(tokens)
    indices: list[int] = []
    values: list[float] = []
    for token, count in counts.items():
        indices.append(zlib.crc32(token.encode("utf-8")) & 0x7FFFFFFF)
        values.append(float(count))
    return models.SparseVector(indices=indices, values=values)


def deterministic_point_id(doc_id: str, page_number: int, ordinal: int) -> str:
    return str(uuid.uuid5(_POINT_NAMESPACE, f"{doc_id}|{page_number}|{ordinal}"))


def deterministic_node_id(doc_id: str, page_number: int, ordinal: int) -> str:
    return hashlib.sha256(f"{doc_id}|{page_number}|{ordinal}".encode("utf-8")).hexdigest()[:32]


@dataclass(frozen=True)
class QdrantIndexes:
    store: "QdrantChunkStore"
    embedder: Embedder
    collection: str = DEFAULT_COLLECTION

    @property
    def node_count(self) -> int:
        return self.store.count(self.collection)


class QdrantChunkStore:
    def __init__(self, client: QdrantClient, *, collection: str = DEFAULT_COLLECTION, dim: int = EMBEDDING_DIM, int8_quantization: bool = True, quantization_quantile: float = 0.99) -> None:
        self.client = client
        self.collection = collection
        self.dim = dim
        self.int8_quantization = int8_quantization
        self.quantization_quantile = quantization_quantile

    @classmethod
    def from_url(cls, url: str, *, collection: str = DEFAULT_COLLECTION, dim: int = EMBEDDING_DIM, api_key: str | None = None, int8_quantization: bool = True) -> "QdrantChunkStore":
        return cls(QdrantClient(url=url, api_key=api_key or None), collection=collection, dim=dim, int8_quantization=int8_quantization)

    @classmethod
    def in_memory(cls, *, collection: str = DEFAULT_COLLECTION, dim: int = EMBEDDING_DIM, int8_quantization: bool = True) -> "QdrantChunkStore":
        return cls(QdrantClient(location=":memory:"), collection=collection, dim=dim, int8_quantization=int8_quantization)

    def _scalar_quantization(self) -> models.ScalarQuantization:
        return models.ScalarQuantization(
            scalar=models.ScalarQuantizationConfig(
                type=models.ScalarType.INT8,
                quantile=self.quantization_quantile,
                always_ram=False,
            ),
        )

    def ensure_collection(self) -> None:
        names = {c.name for c in self.client.get_collections().collections}
        if self.collection in names:
            info = self.client.get_collection(self.collection)
            vectors = info.config.params.vectors
            size = vectors[DENSE_VECTOR].size if isinstance(vectors, dict) else getattr(vectors, "size", None)
            if size not in (None, self.dim):
                raise ValueError(f"Qdrant collection {self.collection} dim {size} != expected {self.dim}; refusing to mix spaces")
            dense = vectors.get(DENSE_VECTOR) if isinstance(vectors, dict) else None
            if self.int8_quantization and dense is not None and dense.quantization_config is None:
                self.client.update_collection(
                    collection_name=self.collection,
                    vectors_config={DENSE_VECTOR: models.VectorParamsDiff(quantization_config=self._scalar_quantization())},
                )
            return
        quantization_config = self._scalar_quantization() if self.int8_quantization else None
        self.client.create_collection(
            collection_name=self.collection,
            vectors_config={
                DENSE_VECTOR: models.VectorParams(size=self.dim, distance=models.Distance.COSINE, on_disk=True, quantization_config=quantization_config),
            },
            sparse_vectors_config={
                SPARSE_VECTOR: models.SparseVectorParams(
                    index=models.SparseIndexParams(on_disk=True),
                    modifier=models.Modifier.IDF,
                ),
            },
        )
        for field, schema_type in PAYLOAD_INDEXES.items():
            self.client.create_payload_index(collection_name=self.collection, field_name=field, field_schema=schema_type)

    def count(self, collection: str | None = None) -> int:
        try:
            result = self.client.count(collection_name=collection or self.collection, exact=True)
        except Exception:
            return 0
        return int(result.count)

    def upsert_nodes(self, nodes: list[TextNode], embedder: Embedder, *, ordinals: dict[tuple[str, int], int] | None = None) -> int:
        """Upsert nodes; ordinal = per-(doc,page) order (supplied or call order)."""
        if not nodes:
            return 0
        self.ensure_collection()
        counters: dict[tuple[str, int], int] = dict(ordinals or {})
        points: list[models.PointStruct] = []
        vectors = embedder.embed([n.text for n in nodes])
        for node, vector in zip(nodes, vectors, strict=True):
            meta = dict(node.metadata or {})
            doc_id = str(meta.get("doc_id") or meta.get("circular_id") or node.node_id)
            page = int(meta.get("page_number") or 1)
            key = (doc_id, page)
            ordinal = counters.get(key, 0)
            counters[key] = ordinal + 1
            payload: dict[str, Any] = dict(meta)
            payload.update(doc_id=doc_id, page_number=page, ordinal=ordinal, text=node.text)
            payload.setdefault("legacy_circular_id", meta.get("circular_id"))
            points.append(models.PointStruct(
                id=deterministic_point_id(doc_id, page, ordinal),
                payload=payload,
                vector={DENSE_VECTOR: vector, SPARSE_VECTOR: sparse_vector(node.text)},
            ))
        # Batch upserts: one giant request for very large docs (>~1500 points)
        # is rejected by Qdrant with HTTP 400 (F10.4, sebi-final_offer:106385).
        for start in range(0, len(points), 256):
            self.client.upsert(collection_name=self.collection, points=points[start:start + 256])
        return len(points)

    def upsert_points(self, points: list[dict]) -> int:
        """Upsert pre-embedded points {id, vector, sparse?, payload} (F10.6 /api/ingest).

        Validates dimension, batches at 256 (F10.4 HTTP400 lesson). Idempotent:
        deterministic UUIDv5 ids make re-upload safe.
        """
        if not points:
            return 0
        self.ensure_collection()
        structs = []
        for pt in points:
            pid = str(pt.get("id") or "")
            try:
                uuid.UUID(pid)
            except ValueError:
                raise ValueError(f"point id {pid!r} is not a UUID (Qdrant requirement)")
            vector = pt.get("vector") or []
            if len(vector) != self.dim:
                raise ValueError(f"point {pt.get('id')}: dim {len(vector)} != {self.dim}")
            vectors: dict = {DENSE_VECTOR: list(vector)}
            sparse = pt.get("sparse")
            if sparse:
                vectors[SPARSE_VECTOR] = models.SparseVector(
                    indices=list(sparse.get("indices") or []), values=list(sparse.get("values") or [])
                )
            structs.append(models.PointStruct(id=str(pt["id"]), payload=dict(pt.get("payload") or {}), vector=vectors))
        for start in range(0, len(structs), 256):
            self.client.upsert(collection_name=self.collection, points=structs[start:start + 256])
        return len(structs)

    def delete_doc(self, doc_id: str) -> None:
        self.client.delete(
            collection_name=self.collection,
            points_selector=models.FilterSelector(filter=models.Filter(must=[
                models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id)),
            ])),
        )

    def replace_doc(self, doc_id: str, nodes: list[TextNode], embedder: Embedder) -> int:
        self.ensure_collection()
        self.delete_doc(doc_id)
        return self.upsert_nodes(nodes, embedder)

    def _to_node(self, point: Any) -> NodeWithScore:
        payload = dict(point.payload or {})
        text = payload.pop("text", "")
        node_id = deterministic_node_id(str(payload.get("doc_id", "")), int(payload.get("page_number", 1)), int(payload.get("ordinal", 0)))
        node = TextNode(text=text, metadata=payload, id_=node_id)
        return NodeWithScore(node=node, score=float(point.score or 0.0))

    def search_dense(self, query_vector: list[float], *, limit: int, filter_: QueryFilter | None = None) -> list[NodeWithScore]:
        result = self.client.query_points(
            collection_name=self.collection, query=query_vector, using=DENSE_VECTOR,
            query_filter=(filter_.to_qdrant_filter() if filter_ else None), limit=limit, with_payload=True,
        )
        return [self._to_node(p) for p in result.points]

    def search_hybrid(self, query_text: str, query_vector: list[float], *, limit: int, filter_: QueryFilter | None = None) -> list[NodeWithScore]:
        qfilter = filter_.to_qdrant_filter() if filter_ else None
        result = self.client.query_points(
            collection_name=self.collection,
            prefetch=[
                models.Prefetch(query=query_vector, using=DENSE_VECTOR, filter=qfilter, limit=limit),
                models.Prefetch(query=sparse_vector(query_text, drop_stopwords=True), using=SPARSE_VECTOR, filter=qfilter, limit=limit),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limit, with_payload=True,
        )
        return [self._to_node(p) for p in result.points]
