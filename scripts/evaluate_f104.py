"""F10.4 retrieval evaluation: OpenCode queries (768) over the PAIL-embedded
INT8 collection, plus same-vector unquantized baseline and scroll-rebuild
restore test. Gold mapping reuses Experiment 3's hard (name-free) questions.
"""
import json, os, sys, time
sys.path.insert(0, 'src')
sys.path.insert(0, 'scripts')

from qdrant_client import QdrantClient, models

from nse_rag.chunk_embed import usage_list_cost, usage_tokens
from nse_rag.embeddings import RemoteEmbedder
from nse_rag.qdrant_store import DENSE_VECTOR, QdrantChunkStore
from probe_cross_source_retrieval import GOLD_IDS, QUESTIONS_HARD

QDRANT_URL = os.environ.get('QDRANT_URL') or 'http://127.0.0.1:6333'
COLLECTION = 'f104_chunks_768'
TMP_NQ = 'f104_noquant_tmp'
TMP_RR = 'f104_restore_tmp'


def oc_embedder():
    return RemoteEmbedder(
        base_url='https://opencode.ai/inference/go/openai/v1',
        api_key=os.environ.get('OPENCODE_API_KEY', ''),
        model='qwen3-embedding-8b', dim=768, dimensions=768,
        batch_size=16, timeout=120,
    )


def doc_ranks(store, qvecs, gold_ids):
    ranks = []
    for qv, gold in zip(qvecs, gold_ids):
        hits = store.search_dense(qv, limit=100)
        rank = None
        for i, h in enumerate(hits, start=1):
            if (h.node.metadata or {}).get('doc_id') == gold:
                rank = i
                break
        ranks.append(rank)
    return ranks


def metrics(ranks):
    kept = [r for r in ranks if r is not None]
    return {
        'recall_at_1': sum(1 for r in ranks if r == 1) / len(ranks),
        'recall_at_5': sum(1 for r in ranks if r is not None and r <= 5) / len(ranks),
        'recall_at_10': sum(1 for r in ranks if r is not None and r <= 10) / len(ranks),
        'mrr': sum(1 / r for r in kept) / len(ranks),
        'ranks': ranks, 'missing_in_top100': len(ranks) - len(kept),
    }


def scroll_all(client, collection):
    points, offset = [], None
    while True:
        batch, offset = client.scroll(collection_name=collection, limit=256, offset=offset, with_vectors=True, with_payload=True)
        points.extend(batch)
        if offset is None:
            return points



def upsert_batched(client, name, points):
    for start in range(0, len(points), 256):
        client.upsert(collection_name=name, points=points[start:start + 256])


def plain_collection(client, name):
    client.create_collection(
        collection_name=name,
        vectors_config={DENSE_VECTOR: models.VectorParams(size=768, distance=models.Distance.COSINE, on_disk=True)},
    )


def main():
    store = QdrantChunkStore.from_url(QDRANT_URL, collection=COLLECTION, dim=768, int8_quantization=True)
    store.ensure_collection()
    questions = [q for q, _ in QUESTIONS_HARD]
    gold_ids = [GOLD_IDS[g] for _, g in QUESTIONS_HARD]
    emb = oc_embedder()
    t0 = time.time()
    qvecs = emb.embed(questions)
    usage = emb.last_usage
    query_cost = {
        'tokens': usage_tokens(usage), 'list_cost_usd': usage_list_cost(usage),
        'basis': 'opencode usage.opencode.list_cost ($0.01/1M input tokens)', 'seconds': round(time.time() - t0, 1),
    }
    print(f'queries embedded: {len(qvecs)} usage={usage}', flush=True)
    prod = metrics(doc_ranks(store, qvecs, gold_ids))
    print('production INT8:', {k: prod[k] for k in ('recall_at_1', 'recall_at_5', 'recall_at_10', 'mrr')}, flush=True)

    client = store.client
    points = scroll_all(client, COLLECTION)
    print(f'scrolled {len(points)} points', flush=True)

    for name in (TMP_NQ, TMP_RR):
        if name in {c.name for c in client.get_collections().collections}:
            client.delete_collection(name)
    plain_collection(client, TMP_NQ)
    upsert_batched(client, TMP_NQ, [
        models.PointStruct(id=p.id, payload=p.payload, vector={DENSE_VECTOR: p.vector[DENSE_VECTOR]}) for p in points])
    nq_store = QdrantChunkStore(client, collection=TMP_NQ, dim=768)
    base = metrics(doc_ranks(nq_store, qvecs, gold_ids))
    print('baseline unquantized:', {k: base[k] for k in ('recall_at_1', 'recall_at_5', 'recall_at_10', 'mrr')}, flush=True)
    client.delete_collection(TMP_NQ)

    plain_collection(client, TMP_RR)
    upsert_batched(client, TMP_RR, [
        models.PointStruct(id=p.id, payload=p.payload, vector={DENSE_VECTOR: p.vector[DENSE_VECTOR]}) for p in points])
    rr_store = QdrantChunkStore(client, collection=TMP_RR, dim=768)
    rr_count = rr_store.count(TMP_RR)
    smoke = doc_ranks(rr_store, qvecs[:3], gold_ids[:3])
    client.delete_collection(TMP_RR)

    def deg(a, b):
        return round((b - a) / b * 100, 2) if b else None

    out = {
        'collection': COLLECTION, 'points': len(points),
        'questions': 'Exp3 hard name-free set (20), gold = Experiment 3 docs',
        'production_int8': prod,
        'baseline_unquantized_same_vectors': base,
        'int8_delta_pct_vs_baseline': {k: deg(prod[k], base[k]) for k in ('recall_at_1', 'recall_at_5', 'recall_at_10', 'mrr')},
        'restore_test': {'method': 'scroll-rebuild into temp collection (snapshot API not used)', 'points': rr_count, 'smoke_ranks_first3': smoke},
        'query_embedding_cost': query_cost,
    }
    json.dump(out, open('eval/f10.4-retrieval-benchmark.json', 'w'), indent=1, ensure_ascii=False)
    print(json.dumps(out, indent=1)[:1200], flush=True)


if __name__ == '__main__':
    main()
