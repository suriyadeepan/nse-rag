"""F10.7 T005: build f107_fp32 (Float32) and f107_uint8 (Uint8 datatype) collections."""
import json, subprocess, sys, time, uuid
sys.path.insert(0, 'src'); sys.path.insert(0, 'scripts')
from pathlib import Path
import numpy as np
from qdrant_client import QdrantClient, models
from f107_eval_common import load_corpus, Uint8Quantizer

URL = 'http://127.0.0.1:6333'
CACHE = Path("data/f107_cache")
corpus = load_corpus()
vecs = np.load(CACHE / "corpus_vectors.npy")
assert vecs.shape == (len(corpus), 768), vecs.shape
meta = json.loads((CACHE / "embed_meta.json").read_text())
q = Uint8Quantizer(meta["scale"])
u8 = np.clip(np.rint(vecs.astype(np.float64) / q.scale * 127.5 + 127.5), 0, 255).astype(np.uint8)
print("quantized", u8.shape, "scale", q.scale, flush=True)
client = QdrantClient(url=URL)
results = {}
for name, datatype, arr in [("f107_fp32", models.Datatype.FLOAT32, vecs), ("f107_uint8", models.Datatype.UINT8, u8)]:
    t0 = time.time()
    try: client.delete_collection(name)
    except Exception: pass
    client.create_collection(name, vectors_config=models.VectorParams(size=768, distance=models.Distance.COSINE, datatype=datatype))
    B = 256
    for s in range(0, len(corpus), B):
        pts = []
        for i in range(s, min(s+B, len(corpus))):
            c = corpus[i]
            pts.append(models.PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, c.point_id_key)),
                vector=arr[i].astype(float).tolist() if datatype == models.Datatype.FLOAT32 else arr[i].astype(int).tolist(),
                payload={"text": c.text, "sha16": c.sha16, "source_file": c.source_file, "chunk_index": c.chunk_index}))
        client.upsert(name, points=pts)
    # wait optimizer green
    for _ in range(120):
        info = client.get_collection(name)
        st = str(getattr(info.optimizer_status, "status", info.optimizer_status))
        if "ok" in st.lower() and "error" not in st.lower(): break
        time.sleep(5)
    cnt = client.count(name).count
    disk = subprocess.run(["docker", "exec", "nse-qdrant-gateb", "du", "-sm", f"/qdrant/storage/collections/{name}"], capture_output=True, text=True)
    mb = int(disk.stdout.split()[0]) if disk.stdout.strip() else -1
    results[name] = {"count": cnt, "disk_mb": mb, "build_s": round(time.time()-t0, 1), "optimizer": st}
    print(name, results[name], flush=True)
(CACHE / "build_meta.json").write_text(json.dumps(results, indent=2))
print("DONE", results)
