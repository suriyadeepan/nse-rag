"""F10.7 T004 (revised): reuse existing f104_chunks_768 PAIL vectors (same space,
cosine 0.9999 verified); embed only texts missing from that collection via PAIL."""
import json, sys, time
sys.path.insert(0, 'src'); sys.path.insert(0, 'scripts')
from pathlib import Path
import numpy as np
from qdrant_client import QdrantClient
from f107_eval_common import load_corpus, sha16, Uint8Quantizer
from nse_rag.embeddings import PailEmbedder
from nse_rag.qdrant_store import DENSE_VECTOR

CACHE = Path("data/f107_cache"); CACHE.mkdir(parents=True, exist_ok=True)
corpus = load_corpus()
want = {}
for c in corpus: want.setdefault(c.sha16, c.text)
client = QdrantClient(url='http://127.0.0.1:6333')
vec_by_sha = {}; offset = None
while True:
    pts, offset = client.scroll('f104_chunks_768', limit=1000, offset=offset, with_payload=True, with_vectors=True)
    for p in pts:
        t = (p.payload or {}).get('text') or ''
        if t:
            s = sha16(t)
            if s in want and s not in vec_by_sha:
                vd = p.vector[DENSE_VECTOR] if isinstance(p.vector, dict) else p.vector
                vec_by_sha[s] = np.asarray(vd, dtype=np.float32)
    if offset is None: break
missing = [s for s in want if s not in vec_by_sha]
print(f"reused={len(vec_by_sha)} missing={len(missing)}", flush=True)
t0 = time.time()
if missing:
    emb = PailEmbedder()
    texts = [want[s] for s in missing]
    for s0 in range(0, len(texts), 8):
        vecs = emb.embed(texts[s0:s0+8])
        for s, v in zip(missing[s0:s0+8], vecs): vec_by_sha[s] = np.asarray(v, dtype=np.float32)
        print(f"embedded missing {min(s0+8,len(texts))}/{len(texts)}", flush=True)
full = np.stack([vec_by_sha[c.sha16] for c in corpus])
assert full.shape == (len(corpus), 768), full.shape
np.save(CACHE / "corpus_vectors.npy", full)
q = Uint8Quantizer.fit(full, quantile=0.999)
meta = {"instances": len(corpus), "unique": len(want), "shape": list(full.shape),
        "source": "reused f104_chunks_768 dense vectors (cosine 0.9999 vs fresh PAIL embed)",
        "reused_unique": len(want) - len(missing), "embedded_missing_unique": len(missing),
        "quantile": 0.999, "scale": q.scale, "missing_embed_s": round(time.time()-t0, 1)}
(CACHE / "embed_meta.json").write_text(json.dumps(meta, indent=2))
print("DONE", meta)
