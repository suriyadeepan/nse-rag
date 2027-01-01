"""F10.7 T004: embed corpus once via PAIL, resumable, deduped by sha16."""
import json, sys, time
sys.path.insert(0, 'src'); sys.path.insert(0, 'scripts')
from pathlib import Path
import numpy as np
from f107_eval_common import load_corpus, Uint8Quantizer
from nse_rag.embeddings import PailEmbedder

CACHE = Path("data/f107_cache"); CACHE.mkdir(parents=True, exist_ok=True)
UNIQ_NPY = CACHE / "unique_vectors.npy"; PROG = CACHE / "embed_progress.json"; MAP = CACHE / "unique_map.json"

corpus = load_corpus()
uniq_texts, uniq_shas, sha_to_idx = [], [], {}
for c in corpus:
    if c.sha16 not in sha_to_idx:
        sha_to_idx[c.sha16] = len(uniq_texts); uniq_texts.append(c.text); uniq_shas.append(c.sha16)
print(f"instances={len(corpus)} unique={len(uniq_texts)}", flush=True)
MAP.write_text(json.dumps({"unique_shas": uniq_shas, "instance_sha_idx": [sha_to_idx[c.sha16] for c in corpus]}))

done = 0
if PROG.exists() and UNIQ_NPY.exists():
    done = int(json.loads(PROG.read_text()).get("done", 0))
    print(f"resuming at {done}", flush=True)
mm = np.lib.format.open_memmap(UNIQ_NPY, mode="w+" if done==0 else "r+", dtype=np.float32, shape=(len(uniq_texts), 768))
emb = PailEmbedder()
t0 = time.time()
B = 8
for s in range(done, len(uniq_texts), B):
    batch = uniq_texts[s:s+B]
    vecs = emb.embed(batch)
    mm[s:s+len(vecs)] = np.asarray(vecs, dtype=np.float32)
    mm.flush()
    done = s + len(vecs)
    PROG.write_text(json.dumps({"done": done, "total": len(uniq_texts), "elapsed_s": round(time.time()-t0,1)}))
    if done % 800 < B or done == len(uniq_texts):
        print(f"{done}/{len(uniq_texts)} elapsed={time.time()-t0:.0f}s", flush=True)
# expand to instances + fit quantizer
uniq = np.load(UNIQ_NPY)
idx = np.asarray(json.loads(MAP.read_text())["instance_sha_idx"])
full = uniq[idx]
np.save(CACHE / "corpus_vectors.npy", full)
q = Uint8Quantizer.fit(full, quantile=0.999)
meta = {"instances": len(corpus), "unique": len(uniq_texts), "shape": list(full.shape),
        "quantile": 0.999, "scale": q.scale, "elapsed_s": round(time.time()-t0,1)}
(CACHE / "embed_meta.json").write_text(json.dumps(meta, indent=2))
print("DONE", meta, flush=True)
